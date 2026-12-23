/* InquiryCRM 前端：纯原生 JS，无外部依赖 */
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const fmt = n => (n || 0).toLocaleString('zh-CN');
const fsize = n => !n ? '—' : (n > 1048576 ? (n/1048576).toFixed(1)+' MB' : (n/1024).toFixed(0)+' KB');
const cut = (s, n) => { s = String(s||''); return s.length > n ? s.slice(0,n)+'…' : s; };

const STATUS = {new:['待处理','progress'],processing:['跟进中','progress'],quoted:['已报价','progress'],closed:['已成交','success'],junk:['无效','danger'],archived:['归档','neutral']};
const tagStatus = s => { const [t,c] = STATUS[s] || [s||'—','neutral']; return `<span class="tag ${c}">${esc(t)}</span>`; };
const tagSource = s => s === 'imap' ? '<span class="tag neutral">IMAP</span>' : s === 'local' ? '<span class="tag">本地缓存</span>' : `<span class="tag neutral">${esc(s||'—')}</span>`;
const LEVEL = {A:['A 重点','level-a'],B:['B 常规','level-b'],C:['C 观察','level-c']};
const PRIO = {urgent:['紧急','p-urgent'],high:['高','p-high'],normal:['普通',''],low:['低','p-low']};
const TSTAT = {open:['待办','progress'],done:['已完成','s-done'],ignored:['已忽略','neutral']};
const ETYPE = {buyer:['终端客户','type-buyer'],distributor:['贸易商/经销商','type-distributor'],contractor:['承包商/设计院','type-contractor'],logistics:['物流/货代','type-logistics'],supplier:['供应商','type-supplier'],service:['服务机构','type-service'],unknown:['待判定','type-unknown']};
const STAGE = {lead:'线索',contacted:'已联系',quoted:'已报价',sample:'样品/打样',contract:'合同',won:'成交',lost:'流失'};
const NODETYPE = {root:'根节点',stage:'阶段',milestone:'里程碑',task:'任务',decision:'决策',risk:'风险',note:'备注',doc:'文档',contact:'联系人'};
const tagLevel = v => { const [t,c] = LEVEL[v] || LEVEL.B; return `<span class="tag ${c}">${t}</span>`; };
const tagPrio = v => { const [t,c] = PRIO[v] || PRIO.normal; return `<span class="tag ${c}">${t}</span>`; };
const tagTodoStatus = v => { const [t,c] = TSTAT[v] || TSTAT.open; return `<span class="tag ${c}">${t}</span>`; };
const tagType = v => { const [t,c] = ETYPE[v] || ETYPE.unknown; return `<span class="tag ${c}">${t}</span>`; };

let S = { view:'today', page:1, size:20, pages:1, lastQuery:'', cfg:null, status:null, todoItems:[],
  projects:[], project:null, tree:null, graph:null, draft:[], node:null, mermaidReady:false };
/* v6.0.2 各模块的状态在这里先建好：后面任何一段初始化出错，别的页面也不会因为「状态不存在」跟着坏
   （曾出现「客户分布统计失败：Cannot set properties of undefined (setting 'items')」） */
Object.assign(S, {
  tabs: [], tabSeq: 1, activeTabId: 0, curDetail: null,
  grid: { store: null, sel: {} },
  cmdk: { open: false, items: [], idx: 0, q: '', seq: 0, timer: 0 },
  bell: { items: [], overdue: 0, today: 0, ts: 0, loaded: false },
  map: { me: null, pid: 0, snapshot: '', timer: 0, saving: false },
  geo: { items: [], key: '', sec: '', map: null, markers: [], loading: false }
});
let toastTimer;

function toast(msg, isErr) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (isErr ? ' err' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = 'toast', 3200);
}
async function api(path, body) {
  const opt = body === undefined ? {} : { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) };
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
function showError(e) { toast('操作失败：' + (e.message || e), true); }

/* 可撤销提示：删除后 8 秒内点「撤销」即可恢复，替代删除前的二次确认。
   只在真的会丢东西时才出现，普通提示仍走 toast。 */
function undoToast(msg, undoBody, onDone, undoUrl, opts) {
  opts = opts || {};
  let bar = document.getElementById('undoBar');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'undoBar';
    bar.className = 'undo-bar';
    document.body.appendChild(bar);
  }
  clearTimeout(undoToast._t);
  bar.innerHTML = '<span class="ub-ic">✓</span><span class="ub-t">' + esc(msg) + '</span>' +
    '<button type="button" class="ub-undo" id="undoBtn">' +
      esc(opts.label || '撤销') + '</button>' +
    '<button type="button" class="ub-x" id="undoClose" aria-label="关闭">✕</button>';
  bar.classList.add('show');
  const hide = () => {
    bar.classList.remove('show');
    clearTimeout(undoToast._t);
  };
  document.getElementById('undoClose').onclick = hide;
  document.getElementById('undoBtn').onclick = async () => {
    if (typeof opts.onClick === 'function') {
      hide();
      try { opts.onClick(); } catch (e) { showError(e); }
      return;
    }
    const btn = document.getElementById('undoBtn');
    btn.disabled = true; btn.textContent = '恢复中…';
    try {
      const r = await api(undoUrl || '/api/trash/restore', undoBody);
      hide();
      toast(r.message, !r.ok);
      if (r.ok && onDone) onDone();
    } catch (e) {
      btn.disabled = false; btn.textContent = '撤销';
      showError(e);
    }
  };
  undoToast._t = setTimeout(hide, 8000);
}

/* ---------------- 导航 ---------------- */
const TITLES = {
  today:['今日工作台','先回询盘，再跟客户，然后盯回款'],
  dashboard:['客户地图与统计','客户分布 · 询盘趋势 · 今日邮件简报'], todos:['待办与日程','每天定时整理需回复邮件 · 邮件简述 · 客户级别联动'],
  inquiries:['询盘收件箱','自动抓取 · 智能识别 · 附件归档'],
  maildigest:['邮件整编','逐封通读正文 · 按项目/公司分组 · 组内按类别分节'],
  customers:['客户 360','背景画像 · 跟进时间线 · 重要级别'],
  pipeline:['销售管道','按阶段推进的客户看板'],
  dedupe:['客户查重与合并','交叉检索 · 客户/物流识别 · 人工确认合并'],
  knowledge:['项目知识树','文档解析 · 双向链接 · 思维导图 · Obsidian 导出'],
  documents:['文档中心','文档归档 · 邮件附件 · 统一入口'],
  attachments:['文档中心 · 邮件附件','已并入文档中心（兼容旧入口）'],
  records:['历史台账','从原 CRM 导入的合同与财务记录'],
  payments:['合同与收款','分批结算 · 预付款抵扣 · 到期提醒'],
  settings:['系统设置','备份恢复 · 邮箱连接 · 每日整理 · 网络访问'],
  logs:['运行日志','同步与系统事件'],
  quotation:['自动报价工作台','多维板材公式引擎 · 报价单 · 彩涂与芯材价目'],
  profiles:['板材版型库与板型图','全系版型检索 · 可编辑 CAD 断面图 · 一键复制出图'],
  packing:['集装箱装箱与托盘核算','20GP / 40GP / 40HQ 载重体积均衡 · 钢托盘包装规则']
};
function go(view) {
  S.view = view;
  document.querySelectorAll('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + view));
  const [t,c] = TITLES[view] || [view || '工作台', '']; $('viewTitle').textContent = t; $('viewCrumb').textContent = c;
  loadView(view);
}
$('nav').addEventListener('click', e => { const b = e.target.closest('.nav-item'); if (b) go(b.dataset.view); });
document.addEventListener('click', e => { const b = e.target.closest('[data-goto]'); if (b) go(b.dataset.goto); });

function loadView(v) {
  if (v === 'today') loadToday();
  else if (v === 'dashboard') loadDashboard();
  else if (v === 'todos') loadTodos();
  else if (v === 'inquiries') loadInquiries();
  else if (v === 'maildigest') loadMailDigest();
  else if (v === 'customers') loadCustomers();
  else if (v === 'pipeline') loadPipeline();
  else if (v === 'dedupe') loadDedupe();
  else if (v === 'knowledge') loadKnowledge();
  else if (v === 'documents') { if (S.docPane === 'fil' && window.loadFiling) { loadFiling(); loadDocuments(); } else loadDocuments(); }
  else if (v === 'attachments') loadAttachments();
  else if (v === 'records') loadRecords();
  else if (v === 'payments') loadPayments();
  else if (v === 'settings') loadSettings();
  else if (v === 'logs') loadLogs();
}

/* ---------------- 概览 ---------------- */
async function loadDashboard() {
  try {
    const d = await api('/api/stats');
    $('navPending').textContent = d.pending ? d.pending : '';
    $('statGrid').innerHTML = [
      ['询盘总数', fmt(d.total), '自动识别并归档', ''],
      ['近 30 天新增', fmt(d.new30), '今日 ' + fmt(d.today) + ' 封', 'ok'],
      ['待处理', fmt(d.pending), '需要跟进回复', 'warn'],
      ['今日待回复', fmt(d.todo_due), '待办到期 / 逾期 ' + fmt(d.todo_open) + ' 条', 'warn'],
      ['客户档案', fmt(d.customers), '含重要级别标记', ''],
      ['附件文件', fmt(d.attachments), '邮件 + 合同附件', '']
    ].map(([k,v,s,c]) => `<div class="stat ${c}"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join('');
    $('navTodos').textContent = d.todo_open ? d.todo_open : '';
    const et=(d.entity_types||[]).map(x=>((ETYPE[x.type]||['待判定'])[0])+' '+x.n).join(' · ');
    $('intelHint').textContent = '去重复核 ' + fmt(d.dedupe_pending||0) + ' 组 · 项目 ' +
      fmt(d.projects||0) + ' 个 / 节点 ' + fmt(d.nodes||0) + ' 个' + (et ? ' · ' + et : '');
    loadDigestPreview();

    const trend = d.trend || [];
    const trendBox = $('trendChart');
    if (trend.length) {
      const mmdd = (s) => String(s || '').slice(5, 10).replace('-', '/');
      const sum30 = trend.reduce((a, x) => a + (Number(x.n) || 0), 0);
      const avg30 = sum30 / trend.length;
      const max = Math.max(1, ...trend.map(x => Number(x.n) || 0));
      let peakIdx = 0;
      trend.forEach((x, idx) => { if ((Number(x.n) || 0) >= (Number(trend[peakIdx].n) || 0)) peakIdx = idx; });
      const peak = trend[peakIdx];

      const W = 540, H = 148, padL = 10, padR = 32, padT = 18, padB = 22;
      const PW = W - padL - padR, PH = H - padT - padB, baseY = H - padB;
      const slot = PW / trend.length;
      const bw = Math.min(18, Math.max(6, Math.floor(slot * 0.54)));
      const avgY = baseY - (avg30 / max) * PH;
      const midVal = Math.round(max / 2);
      const midY = baseY - (midVal / max) * PH;

      let grid = `<line x1="${padL}" y1="${baseY}" x2="${W - padR}" y2="${baseY}" stroke="var(--line)"/>` +
        `<line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="var(--line)" stroke-dasharray="2 3" opacity=".8"/>` +
        `<text x="${W - 2}" y="${padT + 3}" font-size="10" fill="var(--muted)" text-anchor="end">${max}</text>` +
        `<text x="${W - 2}" y="${baseY + 3}" font-size="10" fill="var(--muted)" text-anchor="end">0</text>`;
      if (max >= 2 && midVal > 0 && midVal < max) {
        grid += `<line x1="${padL}" y1="${midY}" x2="${W - padR}" y2="${midY}" stroke="var(--line)" stroke-dasharray="2 3" opacity=".6"/>` +
          `<text x="${W - 2}" y="${midY + 3}" font-size="10" fill="var(--muted)" text-anchor="end">${midVal}</text>`;
      }
      grid += `<line x1="${padL}" y1="${avgY}" x2="${W - padR}" y2="${avgY}" stroke="var(--accent)" stroke-dasharray="3 3" opacity=".75"/>` +
        `<text x="${padL}" y="${Math.max(padT + 9, avgY - 4)}" font-size="9.5" font-weight="600" fill="var(--accent)">均 ${avg30.toFixed(1)}</text>`;

      let bars = '', hits = '';
      trend.forEach((x, i) => {
        const val = Number(x.n) || 0;
        const cx = padL + i * slot + slot / 2;
        const bh = val ? Math.max(3, (val / max) * PH) : 0;
        const by = baseY - bh;
        const isPeak = i === peakIdx && val > 0;
        if (bh > 0) {
          bars += `<rect x="${(cx - bw / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${bw}" height="${bh.toFixed(1)}" rx="1.5" fill="${isPeak ? 'var(--brand)' : 'var(--ed-bar-mute)'}"/>`;
          if (isPeak) {
            bars += `<circle cx="${cx.toFixed(1)}" cy="${by.toFixed(1)}" r="3" fill="var(--brand)"/>`;
            bars += `<text x="${cx.toFixed(1)}" y="${Math.max(11, by - 6).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="700" fill="var(--brand)">${val}</text>`;
          }
        } else {
          bars += `<line x1="${(cx - bw / 2).toFixed(1)}" y1="${baseY}" x2="${(cx + bw / 2).toFixed(1)}" y2="${baseY}" stroke="var(--line-2)" stroke-width="1.5"/>`;
        }
        hits += `<rect class="ed-hit" data-ed-i="${i}" x="${(padL + i * slot).toFixed(1)}" y="${padT}" width="${slot.toFixed(1)}" height="${PH}" fill="transparent"/>`;
      });

      const midIdx = Math.floor((trend.length - 1) / 2);
      const xTicks = `<text x="${padL}" y="${H - 5}" font-size="10" fill="var(--muted)">${esc(mmdd(trend[0].d))}</text>` +
        (trend.length >= 5 ? `<text x="${(padL + midIdx * slot + slot / 2).toFixed(1)}" y="${H - 5}" font-size="10" fill="var(--muted)" text-anchor="middle">${esc(mmdd(trend[midIdx].d))}</text>` : '') +
        `<text x="${W - padR}" y="${H - 5}" font-size="10" fill="var(--muted)" text-anchor="end">${esc(mmdd(trend[trend.length - 1].d))}</text>`;

      trendBox.innerHTML =
        `<div class="ed-lead">` +
          `<div class="ed-hero"><b class="ed-hero-num">${fmt(sum30)}</b><span>封 · 近 ${trend.length} 日合计</span></div>` +
          `<div class="ed-lead-meta"><span>峰值 <b>${peak.n}</b> 封（${esc(mmdd(peak.d))}）</span><span>日均 <b>${avg30.toFixed(1)}</b> 封</span></div>` +
        `</div>` +
        `<div class="ed-svg-wrap">` +
          `<svg viewBox="0 0 ${W} ${H}" width="100%" height="148">${grid}${bars}` +
            `<line id="ovTrendGuide" x1="0" y1="${padT}" x2="0" y2="${baseY}" stroke="var(--brand)" stroke-dasharray="2 2" opacity="0"/>` +
            `${xTicks}${hits}</svg>` +
          `<div class="ed-tip" id="ovTrendTip" hidden></div>` +
        `</div>`;

      const svg = trendBox.querySelector('svg');
      const guide = trendBox.querySelector('#ovTrendGuide');
      const tip = trendBox.querySelector('#ovTrendTip');
      if (svg && guide && tip) {
        svg.querySelectorAll('.ed-hit').forEach(hit => {
          hit.addEventListener('mouseenter', () => {
            const idx = Number(hit.dataset.edI);
            const item = trend[idx];
            if (!item) return;
            const cx = padL + idx * slot + slot / 2;
            guide.setAttribute('x1', cx.toFixed(1));
            guide.setAttribute('x2', cx.toFixed(1));
            guide.setAttribute('opacity', '0.7');
            const pct = sum30 ? ((Number(item.n) || 0) / sum30 * 100).toFixed(1) : '0.0';
            tip.innerHTML = `<div class="ed-tip-d">${esc(item.d)}</div><div><b>${fmt(item.n)}</b> 封询盘 · 占比 ${pct}%</div>`;
            tip.hidden = false;
            const leftPct = (cx / W) * 100;
            tip.style.left = (leftPct > 66 ? Math.max(4, leftPct - 28) : Math.min(72, leftPct + 2)) + '%';
          });
        });
        svg.addEventListener('mouseleave', () => {
          guide.setAttribute('opacity', '0');
          tip.hidden = true;
        });
      }
    } else {
      trendBox.innerHTML = '<div class="empty">暂无询盘数据，同步邮箱后会在这里显示趋势</div>';
    }

    const cArr = d.countries || [];
    const cBox = $('countryList');
    if (cArr.length) {
      const cTotal = cArr.reduce((a, x) => a + (Number(x.n) || 0), 0) || 1;
      const cMax = Math.max(1, ...cArr.map(x => Number(x.n) || 0));
      const segCls = ['is-p1', 'is-p2', 'is-p3'];
      const mosaic = cArr.map((x, i) => {
        const w = Math.max(2, ((Number(x.n) || 0) / cTotal) * 100);
        return `<i class="${segCls[i] || 'is-pn'}" style="width:${w.toFixed(1)}%" title="${esc(x.country)} ${x.n}"></i>`;
      }).join('');
      const cTopPct = Math.round(((Number(cArr[0].n) || 0) / cTotal) * 100);
      cBox.innerHTML =
        `<div class="ed-lead-sm"><span>#1 <b>${esc(cArr[0].country)}</b> 占 <b>${cTopPct}%</b></span><span class="ed-mute">前 ${cArr.length} 市场 · 合计 ${fmt(cTotal)} 封</span></div>` +
        `<div class="ed-mosaic" aria-hidden="true">${mosaic}</div>` +
        `<div class="ed-rank-list">` +
        cArr.map((x, i) => {
          const cnt = Number(x.n) || 0;
          const pct = Math.max(1, Math.round((cnt / cTotal) * 100));
          const w = Math.max(4, (cnt / cMax) * 100);
          const tier = i === 0 ? ' is-top1' : (i <= 2 ? ' is-top3' : '');
          return `<button type="button" class="ed-rank-row${tier}" data-ed-country="${esc(x.country)}" title="点击筛选「${esc(x.country)}」询盘">` +
            `<span class="ed-rank-idx">${String(i + 1).padStart(2, '0')}</span>` +
            `<span class="ed-rank-name">${esc(x.country)}</span>` +
            `<span class="ed-rank-track"><i style="width:${w.toFixed(1)}%"></i></span>` +
            `<span class="ed-rank-val">${fmt(cnt)}</span>` +
            `<span class="ed-rank-pct">${pct}%</span>` +
          `</button>`;
        }).join('') +
        `</div>`;
      cBox.querySelectorAll('[data-ed-country]').forEach(btn => {
        btn.onclick = () => {
          if ($('fQuery')) $('fQuery').value = btn.dataset.edCountry || '';
          go('inquiries');
          if (typeof loadInquiries === 'function') loadInquiries(1);
        };
      });
    } else {
      cBox.innerHTML = '<div class="empty">暂无数据</div>';
    }

    const pArr = d.top_products || [];
    const pBox = $('productList');
    if (pArr.length) {
      const pTotal = pArr.reduce((a, x) => a + (Number(x.n) || 0), 0) || 1;
      const pMax = Math.max(1, ...pArr.map(x => Number(x.n) || 0));
      pBox.innerHTML =
        `<div class="ed-lead-sm"><span>核心词频 <b>Top ${pArr.length}</b></span><span class="ed-mute">聚焦：${pArr.slice(0, 2).map(x => esc(x.name)).join(' · ')}</span></div>` +
        `<div class="ed-kw-grid">` +
        pArr.map((x, i) => {
          const cnt = Number(x.n) || 0;
          const w = Math.max(8, (cnt / pMax) * 100);
          const pct = Math.max(1, Math.round((cnt / pTotal) * 100));
          return `<button type="button" class="ed-kw-cell${i < 2 ? ' is-lead' : ''}" data-ed-kw="${esc(x.name)}" title="点击搜索含「${esc(x.name)}」的询盘">` +
            `<div class="ed-kw-top"><span class="ed-kw-idx">${String(i + 1).padStart(2, '0')}</span><b class="ed-kw-name">${esc(x.name)}</b><span class="ed-kw-val">${fmt(cnt)}</span></div>` +
            `<div class="ed-kw-bot"><span class="ed-kw-track"><i style="width:${w.toFixed(1)}%"></i></span><span class="ed-kw-pct">${pct}%</span></div>` +
          `</button>`;
        }).join('') +
        `</div>`;
      pBox.querySelectorAll('[data-ed-kw]').forEach(btn => {
        btn.onclick = () => {
          if ($('fQuery')) $('fQuery').value = btn.dataset.edKw || '';
          go('inquiries');
          if (typeof loadInquiries === 'function') loadInquiries(1);
        };
      });
    } else {
      pBox.innerHTML = '<div class="empty">暂无数据</div>';
    }

    const st = d.sync || {};
    const chanCard = (name, key) => {
      const x = st[key] || {};
      const ok = !x.error;
      return `<div class="ed-ch-card${ok ? ' is-ok' : ' is-err'}">` +
        `<div class="ed-ch-top"><span class="ed-ch-title"><i class="ed-ch-dot"></i><b>${name}</b></span><span class="ed-ch-st">${ok ? '正常' : '未启用'}</span></div>` +
        `<div class="ed-ch-stats">` +
          `<div><span>新增</span><b>${fmt(x.new)}</b></div>` +
          `<div><span>询盘</span><b>${fmt(x.inquiries)}</b></div>` +
          `<div><span>检查</span><b>${fmt(x.processed)}</b></div>` +
        `</div>` +
        `<div class="ed-ch-note" title="${esc(x.error || '运行正常')}">${x.error ? esc(cut(x.error, 34)) : '双通道自动监听中'}</div>` +
      `</div>`;
    };
    $('syncPanel').innerHTML =
      `<div class="ed-ch-grid">${chanCard('IMAP 实时通道', 'imap')}${chanCard('邮箱大师缓存', 'local')}</div>` +
      `<div class="ed-kv-list">` +
        `<div class="ed-kv-row"><div class="ed-kv-k">最近同步</div><div class="ed-kv-v">${esc(st.last_run || '—')}</div></div>` +
        `<div class="ed-kv-sub">${esc(st.last_result || '尚未同步')}</div>` +
        `<div class="ed-kv-row"><div class="ed-kv-k">全库邮件总量</div><div class="ed-kv-v"><b>${fmt(d.all_mail)}</b> 封 <span class="ed-mute">（含非询盘往来）</span></div></div>` +
      `</div>`;

    $('recentTable').innerHTML = '<thead><tr><th>主题</th><th>发件人</th><th>公司 / 国家</th><th>时间</th><th>附件</th><th>状态</th></tr></thead><tbody>' +
      (d.recent || []).map(r => `<tr data-inq="${r.id}"><td class="cell-main">${esc(r.subject)}</td><td><div>${esc(r.from_name||'—')}</div><div class="cell-sub">${esc(r.from_email)}</div></td><td><div>${esc(r.company||r.customer||'—')}</div><div class="cell-sub">${esc(r.country||'')}</div></td><td class="nowrap">${esc((r.received_at||'').slice(0,16))}</td><td>${r.att_count ? '<span class="tag neutral">'+r.att_count+'</span>' : '—'}</td><td>${tagStatus(r.status)}</td></tr>`).join('') +
      '</tbody>';
    if (!(d.recent||[]).length) $('recentTable').innerHTML += '<tbody><tr><td colspan="6" class="empty">还没有询盘，点右上角「同步邮箱」开始</td></tr></tbody>';
    $('recentTable').querySelectorAll('[data-inq]').forEach(tr => tr.onclick = () => openInquiry(tr.dataset.inq));
  } catch (e) { showError(e); }
}

/* ---------------- 待办中心 / 每日简报 ---------------- */
const todayStr = () => new Date().toLocaleDateString('sv-SE');

async function loadDigestPreview() {
  try {
    const d = await api('/api/todos?batch=' + todayStr() + '&status=open&size=8');
    const items = (d.items || []).slice(0, 6);
    $('digestBox').innerHTML = items.length ? items.map(r => `
      <div class="digest-item" data-todo="${r.id}">
        <div class="dt">${esc(r.title)}</div>
        <div class="ds">${esc(r.summary || '（无简述）')}</div>
        <div class="dm">${tagLevel(r.importance)}${tagPrio(r.priority)}<span>${esc(r.due_date || '')}</span>${r.att_count ? '<span>附件 ' + r.att_count + '</span>' : ''}</div>
      </div>`).join('') :
      `<div class="empty" style="grid-column:1/-1;padding:26px">今日暂无待回复邮件。点「立即整理今日邮件」可重新扫描近段时间的客户邮件并生成简述。</div>`;
    $('digestBox').querySelectorAll('[data-todo]').forEach(x => x.onclick = () => openTodo(x.dataset.todo));
  } catch (e) { showError(e); }
}

async function loadTodos() {
  const q = new URLSearchParams({
    q: $('tQuery').value.trim(), status: $('tStatus').value, priority: $('tPriority').value,
    level: $('tLevel').value, due: $('tDue').value, size: 500
  });
  try {
    const [d, st, dg] = await Promise.all([
      api('/api/todos?' + q.toString()), api('/api/todo/stats'), api('/api/digest')]);
    S.todoItems = d.items || [];
    const openN = (st.by_status || []).filter(x => x.status === 'open').reduce((a, b) => a + b.n, 0);
    $('navTodos').textContent = openN || '';
    $('todoTable').innerHTML = '<thead><tr><th>任务 / 邮件简述</th><th>客户</th><th>级别</th><th>优先级</th><th>到期日</th><th>状态</th><th>操作</th></tr></thead><tbody>' +
      S.todoItems.map(r => `<tr data-todo="${r.id}">
        <td><div class="cell-main" title="${esc(r.title)}">${esc(r.title)}</div><div class="todo-sum">${esc(r.summary || cut(r.detail, 100))}</div></td>
        <td><div>${esc(r.customer || r.from_email || '—')}</div><div class="cell-sub">${esc((r.batch_date || '') + (r.auto ? ' 自动生成' : ' 手动'))}</div></td>
        <td>${tagLevel(r.importance)}</td><td>${tagPrio(r.priority)}</td>
        <td class="nowrap">${esc(r.due_date || '—')}</td><td>${tagTodoStatus(r.status)}</td>
        <td class="nowrap">${r.status === 'open' ? `<button class="btn btn-sm" data-act="done" data-id="${r.id}">完成</button> <button class="btn btn-sm" data-act="ignored" data-id="${r.id}">忽略</button>` : `<button class="btn btn-sm" data-act="open" data-id="${r.id}">重新打开</button>`}</td>
      </tr>`).join('') + '</tbody>';
    if (!S.todoItems.length) $('todoTable').innerHTML += '<tbody><tr><td colspan="7" class="empty">没有匹配的待办。可点「立即整理今日邮件」生成，或放宽筛选条件</td></tr></tbody>';
    $('todoTable').querySelectorAll('[data-todo]').forEach(tr => tr.onclick = e => {
      if (e.target.closest('[data-act]')) return;
      openTodo(tr.dataset.todo);
    });
    $('todoTable').querySelectorAll('[data-act]').forEach(b => b.onclick = async e => {
      e.stopPropagation();
      try { const rr = await api('/api/todo/update', {id: parseInt(b.dataset.id), status: b.dataset.act});
        toast(rr.message, !rr.ok); refreshTodoBadge(); loadTodos(); } catch (err) { showError(err); }
    });
    $('todoCount').textContent = '共 ' + fmt(d.total) + ' 条，当前显示 ' + S.todoItems.length + ' 条';
    $('todoStats').textContent = '未完成 ' + fmt(openN) + ' · 逾期 ' + fmt(st.overdue) +
      ' · 今日生成 ' + fmt(st.today_created) + ' 条';
    $('digestMeta').textContent = dg.exists ?
      ('生成于 ' + esc(dg.generated_at) + ' · 需回复 ' + dg.mail_count + ' 封 · 新建待办 ' + dg.todo_count + ' 条' +
       (dg.pushed ? ' · 已推送' : '')) : '今日尚未生成简报';
    $('digestFull').textContent = dg.content ||
      '今日尚未生成简报。点「立即整理今日邮件」即可扫描未回复邮件、生成简述与待办。';
  } catch (e) { showError(e); }
}

async function refreshTodoBadge() {
  try {
    const d = await api('/api/todo/stats');
    const n = (d.by_status || []).filter(x => x.status === 'open').reduce((a, b) => a + b.n, 0);
    $('navTodos').textContent = n || '';
  } catch (e) { /* 静默 */ }
}

async function runDaily(btn) {
  const b = btn || $('btnDailyRun');
  if (b) { b.disabled = true; b.textContent = '整理中…'; }
  try {
    const r = await api('/api/daily/run', {force: true});
    toast(r.message || r.ok && '整理完成', !r.ok);
    await refreshTodoBadge();
    loadView(S.view);
  } catch (e) { showError(e); }
  if (b) { b.disabled = false; b.textContent = b.id === 'btnDigestRun' ? '立即整理今日邮件' : '立即整理今日邮件'; }
}

async function openTodo(id) {
  let item = S.todoItems.find(x => String(x.id) === String(id));
  if (!item) {
    try { const d = await api('/api/todos?size=2000'); S.todoItems = d.items || [];
      item = S.todoItems.find(x => String(x.id) === String(id)); } catch (e) { showError(e); return; }
  }
  if (!item) return toast('未找到这条待办', true);
  noteDetail('todo', item.id, item.title);
  const meta = (k, v) => `<div class="meta"><div class="k">${k}</div><div class="v">${esc(v || '—')}</div></div>`;
  const opts = (map, cur) => Object.entries(map).map(([k, [t]]) => `<option value="${k}"${k === cur ? ' selected' : ''}>${t}</option>`).join('');
  const pts = (item.points || []).length ? (item.points || []).map(p => `<div class="att-item"><div class="fn">${esc(p)}</div></div>`).join('') : '<div class="hint">未提取到结构化要点</div>';
  openDrawer('待办 #' + item.id, `
    <div class="detail-title">${esc(item.title)}</div>
    <div>${tagTodoStatus(item.status)} ${tagPrio(item.priority)} ${tagLevel(item.importance)} <span class="tag neutral">${item.auto ? '邮件自动生成' : '手动创建'}</span></div>
    <div class="meta-grid">
      ${meta('客户', item.customer)}${meta('客户邮箱', item.from_email)}
      ${meta('邮件主题', item.subject)}${meta('到期日', item.due_date)}
      ${meta('生成批次', item.batch_date)}${meta('创建时间', item.created_at)}
      ${meta('附件数', item.att_count)}${meta('完成时间', item.completed_at)}
    </div>
    <div class="sec-title">邮件内容简述</div>
    <div class="body-text" style="max-height:none">${esc(item.summary || '（无简述）')}</div>
    <div class="sec-title">要点</div>${pts}
    <div class="sec-title">操作</div>
    <div class="filters">
      <select class="select" id="tdStatus">${opts(TSTAT, item.status)}</select>
      <select class="select" id="tdPrio">${opts(PRIO, item.priority)}</select>
      <input class="input" id="tdDue" type="date" value="${esc(item.due_date || '')}" style="max-width:170px">
      <button class="btn btn-primary btn-sm" id="tdSave">保存</button>
      ${item.inquiry_id ? `<button class="btn btn-sm" id="tdMail">查看原邮件</button>` : ''}
      ${item.customer_id ? `<button class="btn btn-sm" id="tdCust">查看客户</button>` : ''}
      ${!item.auto ? `<button class="btn btn-sm" id="tdDel">删除</button>` : ''}
    </div>
    <label class="field" style="margin-top:12px"><span>处理备注</span><textarea class="input textarea" id="tdNotes" rows="2">${esc(item.notes || '')}</textarea></label>
    <div class="sec-title">完整内容</div><pre class="digest-pre">${esc(item.detail || '')}</pre>
  `);
  $('tdSave').onclick = async () => {
    try {
      const rr = await api('/api/todo/update', {id: item.id, status: $('tdStatus').value,
        priority: $('tdPrio').value, due_date: $('tdDue').value, notes: $('tdNotes').value});
      toast(rr.message, !rr.ok); openTodo(item.id); refreshTodoBadge(); loadView(S.view);
    } catch (e) { showError(e); }
  };
  if ($('tdMail')) $('tdMail').onclick = () => { closeDrawer(); openInquiry(item.inquiry_id); };
  if ($('tdCust')) $('tdCust').onclick = () => { closeDrawer(); openCustomer(item.customer_id); };
  if ($('tdDel')) $('tdDel').onclick = async () => {
    try { const rr = await api('/api/todo/delete', {id: item.id}); toast(rr.message, !rr.ok);
      closeDrawer(); loadTodos(); } catch (e) { showError(e); }
  };
}

$('btnTSearch').onclick = () => loadTodos();
$('tQuery').addEventListener('keydown', e => { if (e.key === 'Enter') loadTodos(); });
['tStatus','tPriority','tLevel','tDue'].forEach(id => $(id).onchange = () => loadTodos());
$('btnDailyRun').onclick = () => runDaily($('btnDailyRun'));
$('btnDigestRun').onclick = () => runDaily($('btnDigestRun'));
$('btnTodoXlsx').onclick = () => { window.location = '/api/export/todos.xlsx?' + todoQuery(); };
$('btnTodoCsv').onclick = () => { window.location = '/api/todos.csv?' + todoQuery(); };
$('btnCopyDigest').onclick = async () => {
  try { const d = await api('/api/digest');
    if (!d.exists) return toast('今日尚无简报，请先整理', true);
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(d.content);
    else { const ta = document.createElement('textarea'); ta.value = d.content; document.body.appendChild(ta);
      ta.select(); document.execCommand('copy'); ta.remove(); }
    toast('简报已复制到剪贴板');
  } catch (e) { showError(e); }
};
$('btnPushDigest').onclick = () => pushDigest($('btnPushDigest'));
function todoQuery() {
  return new URLSearchParams({q: $('tQuery').value.trim(), status: $('tStatus').value,
    priority: $('tPriority').value, level: $('tLevel').value, due: $('tDue').value}).toString();
}
async function pushDigest(btn) {
  if (btn.dataset.busy === '1') return;
  const st = $('pushDigestState');
  const label = btn.textContent;
  btn.dataset.busy = '1';
  btn.disabled = true;
  btn.textContent = '推送中…';
  if (st) { st.className = 'hint push-state'; st.textContent = '正在连接 Webhook，最长等待 12 秒…'; }
  try {
    const r = await api('/api/push-digest', {});
    const ok = !!r.ok;
    toast(r.message, !ok);
    if (st) {
      st.className = 'hint push-state ' + (ok ? 'is-ok' : 'is-err');
      let html = esc(r.message);
      if (!ok && r.detail) html += '<span class="ps-detail">' + esc(cut(r.detail, 160)) + '</span>';
      if (r.code === 'no_webhook') html += ' <button class="link" data-goto="settings">去设置里填地址 →</button>';
      if (r.code === 'no_digest') html += ' <button class="link" id="pushRunFirst">先去整理今日邮件 →</button>';
      st.innerHTML = html;
      const runFirst = $('pushRunFirst');
      if (runFirst) runFirst.onclick = () => $('btnDailyRun').click();
    }
  } catch (e) {
    showError(e);
    if (st) { st.className = 'hint push-state is-err'; st.textContent = '请求失败：' + (e.message || e); }
  } finally {
    btn.dataset.busy = '0';
    btn.disabled = false;
    btn.textContent = label;
  }
}
$('btnAddTodo').onclick = () => {
  $('drawerTitle').textContent = '新建待办';
  $('drawerBody').innerHTML = `
    <label class="field"><span>任务标题 *</span><input class="input" id="m_title" data-k="title" placeholder="例如：给 Obeikan 发送 revised quotation"></label>
    <label class="field"><span>到期日</span><input class="input" id="m_due_date" data-k="due_date" type="date" value="${todayStr()}"></label>
    <label class="field"><span>优先级</span><select class="select" id="m_priority" data-k="priority"><option value="normal">普通</option><option value="high">高</option><option value="urgent">紧急</option><option value="low">低</option></select></label>
    <label class="field"><span>备注 / 简述</span><textarea class="input textarea" id="m_detail" data-k="detail" rows="3"></textarea></label>`;
  $('sheetOk').onclick = async () => {
    const body = {}; document.querySelectorAll('#drawerBody [data-k]').forEach(i => body[i.dataset.k] = i.value.trim());
    if (!body.title) return toast('请填写任务标题', true);
    body.summary = body.detail;
    try { const r = await api('/api/todo/add', body); toast(r.message, !r.ok);
      if (r.ok) { closeDrawer(); refreshTodoBadge(); loadTodos(); } } catch (e) { showError(e); }
  };
  openSheet();
};

/* ---------------- 询盘 ---------------- */
async function loadInquiries(page) {
  S.page = page || S.page || 1;
  const q = new URLSearchParams({
    q: $('fQuery').value.trim(), status: $('fStatus').value, source: $('fSource').value,
    country: $('fCountry').value, days: $('fDays').value,
    has_attachment: $('fAtt').checked ? '1' : '', only: $('fOnly').value,
    page: S.page, size: S.size
  });
  try {
    const d = await api('/api/inquiries?' + q.toString());
    S.pages = d.pages || 1;
    const sel = $('fCountry'), cur = sel.value;
    if (d.countries && d.countries.length !== sel.options.length - 1)
      sel.innerHTML = '<option value="">全部国家</option>' + d.countries.map(c => `<option value="${esc(c)}"${c===cur?' selected':''}>${esc(c)}</option>`).join('');
    const nowD = new Date();
    const ymd0 = nowD.toLocaleDateString('sv-SE');
    const yestD = new Date(nowD.getTime() - 86400000).toLocaleDateString('sv-SE');
    const wkAgoD = new Date(nowD.getTime() - 7 * 86400000).toLocaleDateString('sv-SE');

    const fmtRelTime = (ts) => {
      const s = String(ts || '');
      const day = s.slice(0, 10);
      const hm = s.slice(11, 16);
      if (!day) return '—';
      if (day === ymd0) return '今天 ' + hm;
      if (day === yestD) return '昨天 ' + hm;
      return day.slice(5).replace('-', '/') + (hm ? ' ' + hm : '');
    };
    const bucketOf = (ts) => {
      const day = String(ts || '').slice(0, 10);
      if (day === ymd0) return 'today';
      if (day === yestD) return 'yesterday';
      if (day >= wkAgoD) return 'week';
      return 'older';
    };
    const initials = (name) => {
      const s = String(name || '').trim();
      if (!s) return '询';
      if (/^[A-Za-z0-9]/.test(s)) {
        const parts = s.split(/[\s._-]+/).filter(Boolean);
        return parts.length >= 2 ? (parts[0][0] + parts[1][0]).toUpperCase() : s.slice(0, 2).toUpperCase();
      }
      return s.slice(0, 2);
    };
    const shortProducts = (r) => {
      const terms = String(r.products || '').split(',').map(x => x.trim()).filter(Boolean);
      return terms.length ? terms.slice(0, 3).join(' · ') : (r.from_email || '');
    };

    const feedBox = $('inqFeed');
    if (feedBox) {
      if (!d.items.length) {
        feedBox.innerHTML = '<div class="empty">没有匹配的邮件。可切换「全部邮件」或放宽筛选条件</div>';
      } else {
        const groups = { today: [], yesterday: [], week: [], older: [] };
        d.items.forEach(r => groups[bucketOf(r.received_at)].push(r));
        const BUCKETS = [['today', '今天'], ['yesterday', '昨天'], ['week', '近 7 天'], ['older', '更早']];
        feedBox.innerHTML = BUCKETS.map(([k, lbl]) => {
          const list = groups[k];
          if (!list.length) return '';
          return '<div class="v7-iq-sec">' +
            '<div class="v7-iq-sec-hd"><span>' + lbl + '</span><em>' + list.length + ' 封</em><i></i></div>' +
            '<div class="v7-iq-list">' +
            list.map(r => {
              const org = r.customer || r.company || r.from_name || r.from_email || '未知发件人';
              const senderExtra = (r.from_name && r.from_name !== org) ? r.from_name : '';
              const stCls = esc(r.status || 'new');
              const isHigh = (Number(r.score) || 0) >= 10;
              return '<article class="v7-iq-card' + (r.status === 'new' ? ' is-new' : '') + '" data-inq="' + r.id + '">' +
                '<div class="v7-iq-ava" aria-hidden="true">' + esc(initials(org)) + '<i class="v7-iq-dot st-' + stCls + '"></i></div>' +
                '<div class="v7-iq-body">' +
                  '<div class="v7-iq-r1">' +
                    '<div class="v7-iq-who"><b>' + esc(org) + '</b>' +
                      (r.country ? '<span>· ' + esc(r.country) + '</span>' : '') +
                      (senderExtra ? '<span class="v7-iq-sender">' + esc(senderExtra) + '</span>' : '') +
                    '</div>' +
                    '<time class="v7-iq-time">' + esc(fmtRelTime(r.received_at)) + '</time>' +
                  '</div>' +
                  '<div class="v7-iq-subj" title="' + esc(r.subject) + '">' + esc(r.subject || '（无主题）') + '</div>' +
                  '<div class="v7-iq-r3">' +
                    '<div class="v7-iq-meta">' + esc(shortProducts(r)) + '</div>' +
                    '<div class="v7-iq-tags">' +
                      tagStatus(r.status) +
                      (r.att_count ? '<span class="tag neutral">附件 ' + r.att_count + '</span>' : '') +
                      (isHigh ? '<span class="tag warn">高意向</span>' : '') +
                    '</div>' +
                  '</div>' +
                '</div>' +
                '<div class="v7-iq-acts">' +
                  '<button type="button" class="btn btn-sm btn-primary" data-reply="' + r.id + '">回复</button>' +
                  '<button type="button" class="btn btn-sm" data-open="' + r.id + '">详情</button>' +
                '</div>' +
              '</article>';
            }).join('') +
            '</div></div>';
        }).join('');
        feedBox.querySelectorAll('[data-inq]').forEach(card => card.onclick = () => openInquiry(card.dataset.inq));
        feedBox.querySelectorAll('[data-reply]').forEach(b => b.onclick = e => { e.stopPropagation(); openCompose(b.dataset.reply); });
        feedBox.querySelectorAll('[data-open]').forEach(b => b.onclick = e => { e.stopPropagation(); openInquiry(b.dataset.open); });
      }
    }

    $('inqTable').innerHTML = '<thead><tr><th>主题与关键词</th><th>客户 / 发件人</th><th>收件时间</th><th>状态与标记</th><th>操作</th></tr></thead><tbody>' +
      d.items.map(r => {
        const org = r.company || r.customer || '—';
        const isHigh = (Number(r.score) || 0) >= 10;
        return `<tr data-inq="${r.id}">` +
          `<td><div class="cell-main" title="${esc(r.subject)}">${esc(r.subject || '（无主题）')}</div><div class="cell-sub">${esc(cut(shortProducts(r), 60))}</div></td>` +
          `<td><div>${esc(org)}</div><div class="cell-sub">${esc([r.country, r.from_name || r.from_email].filter(Boolean).join(' · '))}</div></td>` +
          `<td class="nowrap">${esc(fmtRelTime(r.received_at))}</td>` +
          `<td><div class="v7-iq-tags">${tagStatus(r.status)}${r.att_count ? '<span class="tag neutral">附件 ' + r.att_count + '</span>' : ''}${isHigh ? '<span class="tag warn">高意向</span>' : ''}</div></td>` +
          `<td class="nowrap"><button class="btn btn-sm btn-primary" data-reply="${r.id}">回复</button></td></tr>`;
      }).join('') + '</tbody>';
    if (!d.items.length) $('inqTable').innerHTML += '<tbody><tr><td colspan="5" class="empty">没有匹配的邮件。可切换「全部邮件」或放宽筛选条件</td></tr></tbody>';
    $('inqTable').querySelectorAll('[data-inq]').forEach(tr => tr.onclick = () => openInquiry(tr.dataset.inq));
    $('inqTable').querySelectorAll('[data-reply]').forEach(b => b.onclick = e => { e.stopPropagation(); openCompose(b.dataset.reply); });
    if (window.TDApplyInqView) {
      window.TDApplyInqView();
      requestAnimationFrame(() => window.TDApplyInqView && window.TDApplyInqView());
    }
    $('inqCount').textContent = '共 ' + fmt(d.total) + ' 条';
    $('pageInfo').textContent = S.page + ' / ' + Math.max(1,S.pages);
  } catch (e) { showError(e); }
}
$('btnSearch').onclick = () => loadInquiries(1);
$('fQuery').addEventListener('keydown', e => { if (e.key === 'Enter') loadInquiries(1); });
['fStatus','fSource','fCountry','fDays','fOnly'].forEach(id => $(id).onchange = () => loadInquiries(1));
$('fAtt').onchange = () => loadInquiries(1);
$('prevPage').onclick = () => { if (S.page > 1) loadInquiries(S.page-1); };
$('nextPage').onclick = () => { if (S.page < S.pages) loadInquiries(S.page+1); };
$('btnExport').onclick = () => { const q = new URLSearchParams({q:$('fQuery').value,only:$('fOnly').value}); window.location = '/api/export/inquiries.csv?' + q; };

/* ---------------- 客户 ---------------- */
function customerQuery() {
  return new URLSearchParams({q: $('cQuery').value.trim(), level: $('cLevel').value,
    country: $('cCountry').value, entity_type: $('cType').value,
    stage: $('cStage').value}).toString();
}
async function loadCustomers() {
  try {
    const d = await api('/api/customers?' + customerQuery());
    const sel = $('cCountry'), cur = sel.value;
    if (d.countries && d.countries.length !== sel.options.length - 1)
      sel.innerHTML = '<option value="">全部国家</option>' + d.countries.map(x => `<option value="${esc(x)}"${x === cur ? ' selected' : ''}>${esc(x)}</option>`).join('');
    // v5.3：按确认的设计稿收成 7 列；邮箱、来源、询盘数等放进点开后的详情
    const ago = (t) => { if (!t) return '—'; const d0 = new Date(t.slice(0, 10)); const n = Math.floor((Date.now() - d0) / 864e5); return n <= 0 ? '今天' : n === 1 ? '昨天' : n + ' 天前'; };
    $('custTable').innerHTML = '<thead><tr><th>客户</th><th>级别</th><th>分类</th><th>阶段</th><th>最近往来</th><th>下一步</th><th class="num">未收款</th></tr></thead><tbody>' +
      d.items.map(r => { const last = [r.last_act, r.last_at, r.last_inquiry_at].filter(Boolean).sort().pop() || ''; const days = last ? Math.floor((Date.now() - new Date(last.slice(0, 10))) / 864e5) : 0;
        return `<tr data-cust="${r.id}"><td><div class="cell-main">${esc(r.company_name)}</div><div class="cell-sub">${esc([r.country, r.contact_person].filter(Boolean).join('　') || r.email || '')}</div></td>` +
        `<td>${tagLevel(r.level)}</td><td>${esc(r.category || '—')}</td><td><span class="stage-t st-${esc(r.stage || 'lead')}">${esc(STAGE[r.stage] || '线索')}</span></td>` +
        `<td class="nowrap${days >= 10 && !['won', 'lost'].includes(r.stage) ? ' due-t' : ''}">${esc(ago(last))}</td>` +
        `<td class="next-t">${esc(r.next_action || '—')}${r.todo_open ? ` <span class="tag warn">${r.todo_open} 条待办</span>` : ''}</td>` +
        `<td class="num${r.owing > 0.005 ? ' due-t' : ' mute-t'}">${r.owing > 0.005 ? esc((r.owing_cur || '') + ' ' + Math.round(r.owing).toLocaleString('en-US')) : '—'}</td></tr>`; }).join('') + '</tbody>';
    if (!d.items.length) $('custTable').innerHTML += '<tbody><tr><td colspan="7" class="empty">暂无客户，同步询盘后会自动建档</td></tr></tbody>';
    $('custTable').querySelectorAll('[data-cust]').forEach(tr => tr.onclick = () => openCustomer(tr.dataset.cust));
  } catch (e) { showError(e); }
}
$('btnCSearch').onclick = loadCustomers;
$('cQuery').addEventListener('keydown', e => { if (e.key === 'Enter') loadCustomers(); });
['cLevel', 'cCountry', 'cType', 'cStage'].forEach(id => $(id).onchange = loadCustomers);
$('btnExportXlsx').onclick = () => { window.location = '/api/export/customers.xlsx?' + customerQuery(); };
$('btnAutoLevel').onclick = async () => {
  try { const r = await api('/api/customer/auto-level', {apply: true}); toast(r.message, !r.ok); loadCustomers(); }
  catch (e) { showError(e); }
};
$('btnAddCustomer').onclick = () => {
  $('drawerTitle').textContent = '新建客户';
  $('drawerBody').innerHTML = ['company_name:公司名称 *','contact_person:联系人','email:邮箱','phone:电话','country:国家 / 地区','notes:备注']
    .map(s => { const [k,l] = s.split(':'); return `<label class="field"><span>${l}</span><input class="input" id="m_${k}" data-k="${k}"></label>`; }).join('');
  $('sheetOk').onclick = async () => {
    const body = {}; document.querySelectorAll('#drawerBody input').forEach(i => body[i.dataset.k] = i.value.trim());
    try { const r = await api('/api/customer/add', body); toast(r.message, !r.ok); if (r.ok) { closeDrawer(); loadCustomers(); } } catch(e){ showError(e); }
  };
  openSheet();
};

/* ---------------- 销售管道 ---------------- */
async function loadPipeline() {
  try {
    const d = await api('/api/pipeline');
    $('pipelineMeta').textContent = '共 ' + d.total + ' 个客户 · 修改阶段会写入客户时间线';
    $('kanban').innerHTML = (d.stages || []).map(col => `
      <div class="kanban-col"><h3>${esc(col.label)}<span>${col.items.length}</span></h3>
        ${col.items.map(r => `<div class="kanban-card" data-cust="${r.id}">
          <div class="kc-name">${esc(r.company_name)}</div>
          <div class="kc-meta">${tagLevel(r.importance)}${tagType(r.entity_type)}<span>${esc(r.country||'')}</span></div>
          ${r.next_action ? `<div class="kc-next${r.overdue?' overdue':''}">下一步：${esc(cut(r.next_action,52))}${r.overdue?' ⚠ 已逾期':''}</div>` : ''}
          <div class="kc-meta"><span>${esc((r.last_at||'').slice(0,10)||'—')}</span>${r.open_todos?'<span class="tag warn">待办 '+r.open_todos+'</span>':''}</div>
          <select data-stage="${r.id}">${Object.entries(STAGE).map(([k,v])=>`<option value="${k}"${k===r.stage?' selected':''}>${v}</option>`).join('')}</select>
        </div>`).join('') || '<div class="hint">暂无客户</div>'}
      </div>`).join('');
    $('kanban').querySelectorAll('[data-cust]').forEach(el => el.onclick = e => {
      if (e.target.closest('select')) return; openCustomer(el.dataset.cust); });
    $('kanban').querySelectorAll('[data-stage]').forEach(sel => sel.onchange = async e => {
      e.stopPropagation();
      try { const r = await api('/api/customer/stage', {id:parseInt(sel.dataset.stage), stage:sel.value});
        toast(r.message,!r.ok); loadPipeline(); } catch(err){ showError(err); }
    });
  } catch (e) { showError(e); }
}
$('btnPipelineRefresh').onclick = loadPipeline;

/* ---------------- 去重复核 ---------------- */
async function loadDedupe() {
  try {
    const d = await api('/api/dedupe/candidates');
    const counts = (d.counts||[]).reduce((a,x)=>{a[x.tier]=x.n;return a;},{});
    $('dedupeMeta').textContent = '高 ' + fmt(counts.high||0) + ' · 中 ' + fmt(counts.medium||0) + ' · 低 ' + fmt(counts.low||0) + ' 组';
    $('navDedupe').textContent = (d.items||[]).length ? d.items.length : '';
    $('dedupeList').innerHTML = (d.items||[]).map(r => `
      <div class="cand-card">
        <div class="cand-head"><span class="tag ${r.tier==='high'?'warn':r.tier==='medium'?'progress':'neutral'}">${r.tier==='high'?'高置信':r.tier==='medium'?'待确认':'低置信'}</span>
          <span class="hint">匹配分 ${r.score} · 相似度证据见下</span></div>
        <div class="cand-sides">
          <div class="cand-side"><div class="cs-name">#${r.a_id} ${esc(r.a_name)}</div><div class="cs-sub">${esc(r.a_email||'—')} · ${esc(r.a_country||'—')}</div><div class="kc-meta">${tagType(r.a_type)}${tagLevel(r.a_level)}<span>询盘 ${r.a_inq}</span></div></div>
          <div class="cand-vs">⇄</div>
          <div class="cand-side"><div class="cs-name">#${r.b_id} ${esc(r.b_name)}</div><div class="cs-sub">${esc(r.b_email||'—')} · ${esc(r.b_country||'—')}</div><div class="kc-meta">${tagType(r.b_type)}${tagLevel(r.b_level)}<span>询盘 ${r.b_inq}</span></div></div>
        </div>
        <div class="cand-keys">${(r.keys||[]).map(k=>`<span class="cand-key">${esc(k.key)}：${esc(k.value)}</span>`).join('')}
          ${(r.conflicts||[]).map(k=>`<span class="cand-conflict">冲突 ${esc(k.field)}：${esc(k.a)} / ${esc(k.b)}</span>`).join('')}</div>
        <div class="cand-actions">
          ${r.tier!=='low' ? `<button class="btn btn-primary btn-sm" data-merge="${r.id}" data-a="${r.a_id}" data-b="${r.b_id}">确认合并</button>`:'<span class="hint">低置信仅提示，不提供合并</span>'}
          <button class="btn btn-sm" data-ignore="${r.id}">标记非重复</button>
          <button class="btn btn-sm" data-cust="${r.a_id}">查看 A</button><button class="btn btn-sm" data-cust="${r.b_id}">查看 B</button>
        </div>
      </div>`).join('') || '<div class="empty">暂无待复核候选。点「扫描重复候选」开始（扫描不会改动任何客户数据）。</div>';
    $('dedupeList').querySelectorAll('[data-merge]').forEach(b => b.onclick = async () => {
      const a=parseInt(b.dataset.a), bb=parseInt(b.dataset.b);
      if (!(await tdConfirm('确认把这两个客户档案合并？\n关联记录会转移到保留方，被合并方保留为 merged，可在合并记录中撤销。', { title: '合并重复客户' }))) return;
      try { const r=await api('/api/dedupe/merge',{a_id:a,b_id:bb}); toast(r.message,!r.ok); loadDedupe(); loadMergeLogs(); } catch(e){showError(e);}
    });
    $('dedupeList').querySelectorAll('[data-ignore]').forEach(b => b.onclick = async () => {
      try { const r=await api('/api/dedupe/ignore',{id:parseInt(b.dataset.ignore)}); toast(r.message,!r.ok); loadDedupe(); } catch(e){showError(e);}
    });
    $('dedupeList').querySelectorAll('[data-cust]').forEach(b => b.onclick = () => openCustomer(b.dataset.cust));
    loadMergeLogs();
  } catch (e) { showError(e); }
}
async function loadMergeLogs() {
  try {
    const d = await api('/api/merge/logs');
    $('mergeLogs').innerHTML = (d.items||[]).map(r => `<div class="att-item"><div class="fn">#${r.winner_id} ${esc(r.winner_name||'')} ← #${r.loser_id} ${esc(r.loser_name||'')}　<span class="hint">${esc(r.created_at)}</span></div>
      ${r.undone?'<span class="tag neutral">已撤销</span>':`<button class="btn btn-sm" data-undo="${r.id}">撤销</button>`}</div>`).join('') || '<div class="hint">暂无合并记录</div>';
    $('mergeLogs').querySelectorAll('[data-undo]').forEach(b => b.onclick = async () => {
      if (!(await tdConfirm('撤销这次合并？关联记录需按快照人工核对。', { title: '撤销客户合并', danger: true }))) return;
      try { const r=await api('/api/dedupe/undo',{log_id:parseInt(b.dataset.undo)}); toast(r.message,!r.ok); loadMergeLogs(); loadDedupe(); } catch(e){showError(e);}
    });
  } catch (e) { showError(e); }
}
$('btnDedupeScan').onclick = async () => {
  const b=$('btnDedupeScan'); b.disabled=true; b.textContent='扫描中…';
  try { const r=await api('/api/dedupe/scan',{}); toast(r.message,!r.ok); loadDedupe(); }
  catch(e){showError(e);} b.disabled=false; b.textContent='扫描重复候选';
};
$('btnClassify').onclick = async () => {
  const b=$('btnClassify'); b.disabled=true; b.textContent='判定中…';
  try { const r=await api('/api/entity/classify',{overwrite:true}); toast(r.message,!r.ok); loadDedupe(); }
  catch(e){showError(e);} b.disabled=false; b.textContent='重新判定客户 / 物流公司';
};
$('btnRefreshMerge').onclick = loadMergeLogs;

/* ---------------- 项目知识树 ---------------- */
async function loadKnowledge() {
  try {
    const d = await api('/api/projects');
    S.projects = d.items || [];
    $('projectList').innerHTML = S.projects.map(p => `<div class="proj-item${S.project===p.id?' on':''}" data-proj="${p.id}">
      <div class="pi-name">${esc(p.name)}</div><div class="pi-sub">${esc(p.code||'')} · ${p.node_count||0} 节点 · ${p.doc_count||0} 文档</div></div>`).join('') || '<div class="hint">暂无项目，点右上「+ 新建」创建</div>';
    $('projectList').querySelectorAll('[data-proj]').forEach(el => el.onclick = () => selectProject(parseInt(el.dataset.proj)));
    if (!S.project && S.projects.length) selectProject(S.projects[0].id);
    else if (S.project) renderDocList();
  } catch (e) { showError(e); }
}
async function selectProject(pid) {
  S.project = pid; S.draft = []; $('draftPanel').style.display='none'; $('nodePanel').style.display='none';
  document.querySelectorAll('.proj-item').forEach(el=>el.classList.toggle('on', parseInt(el.dataset.proj)===pid));
  try {
    const [t,g] = await Promise.all([api('/api/projects/'+pid+'/tree'), api('/api/projects/'+pid+'/graph')]);
    S.tree=t; S.graph=g;
    $('projTitle').textContent = t.item.name + ' · 知识树';
    renderDocList(); renderTreeArea();
  } catch (e) { showError(e); }
}
function renderDocList() {
  const docs = (S.tree&&S.tree.docs)||[];
  $('docList').innerHTML = docs.map(x=>`<div class="doc-item">${esc(x.file_name)} <span class="hint">· ${esc(x.parse_status==='parsed'?'已解析':'需 OCR')}</span></div>`).join('') || '<div class="hint">暂无文档</div>';
}
function allNodes() { return (S.tree&&S.tree.nodes)||[]; }
function renderTreeArea() {
  const mode=$('viewMode').value;
  const tb=$('mapToolbar');
  if (tb) tb.hidden = mode!=='mind';
  if (mode==='tree') renderTree();
  else if (mode==='mind') renderMindMap();
  else if (mode==='graph') renderGraphSVG();
  else renderMermaid();
}
function nodeRowsHtml(nodes, depth) {
  return nodes.map(n => `<div class="tree-node" style="margin-left:${Math.min(depth,8)*4}px">
    <div class="tree-row" data-node="${n.id}">
      <span class="tr-dot" style="background:${n.status==='done'?'#159a6b':n.node_type==='risk'?'#d84b4b':n.node_type==='milestone'?'#e2762c':'#2f5fe0'}"></span>
      <span class="tr-title">${esc(n.title)}</span>
      <span class="tag neutral">${esc(NODETYPE[n.node_type]||n.node_type)}</span>
      ${n.owner?`<span class="tr-meta">${esc(n.owner)}</span>`:''}
      ${n.due_date?`<span class="tr-meta">${esc(n.due_date.slice(0,10))}</span>`:''}
      ${(n.backlinks||[]).length?`<span class="tr-meta">反向链接 ${n.backlinks.length}</span>`:''}
    </div>
    ${n.children&&n.children.length?nodeRowsHtml(n.children,depth+1):''}</div>`).join('');
}
function renderTree() {
  const roots=(S.tree&&S.tree.roots)||[];
  $('treeArea').innerHTML = roots.length ? nodeRowsHtml(roots,0) : '<div class="empty">暂无节点，上传项目文本或点「+ 节点」创建</div>';
  $('treeArea').querySelectorAll('[data-node]').forEach(el=>el.onclick=()=>openNode(parseInt(el.dataset.node)));
}
function svgLayout(nodes, edges, links) {
  const byId={}; nodes.forEach(n=>byId[n.id]=n);
  const depth={}; nodes.forEach(n=>{ let d=0,cur=n,seen=new Set();
    while(cur.parent&&byId[cur.parent]&&!seen.has(cur.id)){seen.add(cur.id);d++;cur=byId[cur.parent];} depth[n.id]=d; });
  const groups={}; nodes.forEach(n=>{const d=Math.min(depth[n.id],6);(groups[d]=groups[d]||[]).push(n);});
  const pos={}; const W=Math.max(660, Object.values(groups).reduce((m,g)=>Math.max(m,g.length),0)*160);
  Object.keys(groups).forEach(d=>{ groups[d].forEach((n,i)=>{ pos[n.id]={x:90+i*((W-120)/Math.max(1,groups[d].length)),y:60+Number(d)*92}; }); });
  const maxY=60+Math.max(1,Object.keys(groups).length)*92+40;
  let lines='';
  (edges||[]).forEach(e=>{ if(pos[e.from]&&pos[e.to]) lines+=`<path d="M${pos[e.from].x},${pos[e.from].y} C${pos[e.from].x},${(pos[e.from].y+pos[e.to].y)/2} ${pos[e.to].x},${(pos[e.from].y+pos[e.to].y)/2} ${pos[e.to].x},${pos[e.to].y}" fill="none" stroke="#e2762c" stroke-width="1.2" stroke-dasharray="4 3" opacity=".75"/>`; });
  (links||[]).forEach(e=>{ if(pos[e.from]&&pos[e.to]) lines+=`<line x1="${pos[e.from].x}" y1="${pos[e.from].y}" x2="${pos[e.to].x}" y2="${pos[e.to].y}" stroke="#9aa8c4" stroke-width="1" stroke-dasharray="2 3" opacity=".6"/>`; });
  nodes.forEach(n=>{ if(n.parent&&pos[n.parent]&&pos[n.id]) lines=`<line x1="${pos[n.parent].x}" y1="${pos[n.parent].y}" x2="${pos[n.id].x}" y2="${pos[n.id].y}" stroke="#c8d2e6" stroke-width="1"/>`+lines; });
  let dots=''; nodes.forEach(n=>{const p=pos[n.id]; if(!p)return;
    dots+=`<g data-node="${n.id}" style="cursor:pointer"><rect x="${p.x-72}" y="${p.y-20}" width="144" height="40" rx="9" fill="#fff" stroke="${n.node_type==='risk'?'#d84b4b':'#c8d2e6'}" stroke-width="1"/>
    <text x="${p.x}" y="${p.y+4}" text-anchor="middle" font-size="11.5" fill="#182235">${esc(cut(n.title,15))}</text></g>`; });
  return `<div class="mind-wrap"><svg viewBox="0 0 ${W} ${maxY}" width="100%" height="${Math.min(maxY,430)}" style="min-width:${W}px">${lines}${dots}</svg></div>`;
}
function renderMindSVG() {
  const nodes=(S.graph&&S.graph.nodes)||[];
  $('treeArea').innerHTML = nodes.length ? svgLayout(nodes,[],[]) : '<div class="empty">暂无节点</div>';
  bindSvgNodes();
}
function renderGraphSVG() {
  const g=S.graph||{nodes:[],edges:[],links:[]};
  $('treeArea').innerHTML = g.nodes.length ? svgLayout(g.nodes,g.edges,g.links) : '<div class="empty">暂无节点</div>';
  bindSvgNodes();
}
function bindSvgNodes() {
  $('treeArea').querySelectorAll('[data-node]').forEach(el=>el.onclick=()=>openNode(parseInt(el.dataset.node)));
}
async function ensureMermaid() {
  if (S.mermaidReady) return true;
  try {
    await new Promise((res,rej)=>{ const s=document.createElement('script');
      s.src='/static/vendor/mermaid.min.js'; s.onload=res; s.onerror=rej; document.head.appendChild(s); });
    window.mermaid.initialize({startOnLoad:false, securityLevel:'loose', theme:'default'});
    S.mermaidReady=true; return true;
  } catch(e){ return false; }
}
async function renderMermaid() {
  if (!S.project) return;
  const kind=$('mermaidKind').value;
  try {
    const code = await (await fetch('/api/projects/'+S.project+'/export/mermaid?kind='+kind)).text();
    if (!await ensureMermaid()) throw new Error('离线图表组件未加载');
    const {svg} = await window.mermaid.render('mmd'+Date.now(), code);
    $('treeArea').innerHTML = '<div class="mind-wrap">'+svg+'</div>';
  } catch(e) {
    $('treeArea').innerHTML = '<div class="empty">Mermaid 渲染不可用，已可改用「思维导图 / 关系图」零依赖视图。<br>'+esc(e.message)+'</div>';
  }
}
$('viewMode').onchange = renderTreeArea;
$('mermaidKind').onchange = () => { if($('viewMode').value==='mermaid') renderMermaid(); };

function openNode(nid) {
  const n=allNodes().find(x=>x.id===nid); if(!n) return;
  S.node=n; $('nodePanel').style.display='block'; $('nodeIdHint').textContent='#'+n.id;
  $('nTitle').value=n.title||''; $('nOwner').value=n.owner||'';
  $('nStart').value=(n.start_date||'').slice(0,10); $('nDue').value=(n.due_date||'').slice(0,10);
  $('nContent').value=n.content_md||''; $('nStatus').value=n.status||'open';
  $('nPriority').value=n.priority||'normal';
  $('nType').innerHTML=Object.entries(NODETYPE).map(([k,v])=>`<option value="${k}"${k===n.node_type?' selected':''}>${v}</option>`).join('');
  $('nBacklinks').textContent='反向链接：'+((n.backlinks||[]).map(x=>x.title).join('、')||'无')+'　关联业务对象：'+((n.refs||[]).map(x=>x.ref_type+'#'+x.ref_id).join('、')||'无');
  $('nodePanel').scrollIntoView({behavior:'smooth',block:'nearest'});
}
$('btnCloseNode').onclick = () => { $('nodePanel').style.display='none'; S.node=null; };
$('btnSaveNode').onclick = async () => {
  if (!S.node || !S.project) return;
  try { const r=await api('/api/node',{project_id:S.project,id:S.node.id,title:$('nTitle').value.trim(),
    node_type:$('nType').value,status:$('nStatus').value,priority:$('nPriority').value,
    owner:$('nOwner').value.trim(),start_date:$('nStart').value,due_date:$('nDue').value,
    content_md:$('nContent').value});
    toast(r.message,!r.ok); await selectProject(S.project); } catch(e){showError(e);}
};
$('btnAddChild').onclick = async () => {
  if (!S.node || !S.project) return;
  try { const r=await api('/api/node',{project_id:S.project,parent_id:S.node.id,title:'新任务',node_type:'task'});
    toast(r.message,!r.ok); await selectProject(S.project); openNode(r.id); } catch(e){showError(e);}
};
$('btnDeleteNode').onclick = async () => {
  if (!S.node || !(await tdConfirm('删除这个节点？', { title: '删除知识树节点', danger: true }))) return;
  try { const r=await api('/api/node/delete',{project_id:S.project,id:S.node.id});
    toast(r.message,!r.ok); if(r.ok){$('nodePanel').style.display='none';S.node=null;} await selectProject(S.project); } catch(e){showError(e);}
};
$('btnAddRootNode').onclick = async () => {
  if (!S.project) return toast('请先选择项目',true);
  try { const r=await api('/api/node',{project_id:S.project,title:'新节点',node_type:'stage'});
    toast(r.message,!r.ok); await selectProject(S.project); openNode(r.id); } catch(e){showError(e);}
};

$('btnNewProject').onclick = () => {
  $('drawerTitle').textContent='新建项目';
  $('drawerBody').innerHTML = `
    <label class="field"><span>项目名称 *</span><input class="input" id="m_pname"></label>
    <label class="field"><span>项目编号</span><input class="input" id="m_pcode" placeholder="留空自动生成"></label>
    <label class="field"><span>关联客户 ID（可留空）</span><input class="input" id="m_pcustomer" type="number"></label>
    <label class="field"><span>负责人</span><input class="input" id="m_powner"></label>
    <label class="field"><span>项目说明</span><textarea class="input textarea" id="m_pdesc" rows="3"></textarea></label>`;
  $('sheetOk').onclick = async () => {
    const name=$('m_pname').value.trim(); if(!name) return toast('请填写项目名称',true);
    try { const r=await api('/api/projects',{name,code:$('m_pcode').value.trim(),
      customer_id:parseInt($('m_pcustomer').value)||null,owner:$('m_powner').value.trim(),
      description:$('m_pdesc').value.trim()});
      toast(r.message,!r.ok); if(r.ok){closeDrawer();S.project=r.id;await loadKnowledge();await selectProject(r.id);} } catch(e){showError(e);}
  };
  openSheet();
};
function fileToBase64(file) {
  return new Promise((res,rej)=>{ const fr=new FileReader();
    fr.onload=()=>res(String(fr.result).split(',')[1]||''); fr.onerror=rej; fr.readAsDataURL(file); });
}
async function uploadFiles(files) {
  if (!S.project) return toast('请先选择或新建项目',true);
  if (!files || !files.length) return;
  for (const f of files) {
    $('uploadHint').textContent='正在解析 '+f.name+' …';
    try {
      const data=await fileToBase64(f);
      const r=await api('/api/docs/upload',{project_id:S.project,file_name:f.name,data_base64:data});
      toast(r.message,!r.ok);
      if (r.ok && r.outline && r.outline.count) { S.draft=r.outline.draft; S.draftDocId=r.doc_id; renderDraft(); }
      await selectProject(S.project);
    } catch(e){ showError(e); }
  }
  $('uploadHint').textContent='点击选择或拖入 txt / md / docx / xlsx / pdf（≤20MB）';
  $('fileInput').value='';
}
$('fileInput').onchange = e => uploadFiles(e.target.files);
const ub=document.querySelector('.upload-box');
ub.ondragover = e => { e.preventDefault(); ub.style.borderColor='#2f5fe0'; };
ub.ondragleave = () => { ub.style.borderColor=''; };
ub.ondrop = e => { e.preventDefault(); ub.style.borderColor=''; uploadFiles(e.dataTransfer.files); };
function renderDraft() {
  $('draftPanel').style.display='block';
  $('draftMeta').textContent='共 '+S.draft.length+' 个节点草案，可调整类型后确认入库';
  $('draftList').innerHTML=S.draft.map((x,i)=>`<div class="draft-item">
    <input type="checkbox" data-di="${i}" checked>
    <span class="tag neutral">L${x.level}</span>
    <span class="di-title" title="${esc(x.title)}">${esc(x.title)}</span>
    <select data-dt="${i}">${Object.entries(NODETYPE).map(([k,v])=>`<option value="${k}"${k===x.node_type?' selected':''}>${v}</option>`).join('')}</select>
    <span class="hint">${esc(x.due_date||'—')} ${esc(x.owner||'')}</span></div>`).join('');
  $('draftList').querySelectorAll('[data-dt]').forEach(s=>s.onchange=()=>{S.draft[parseInt(s.dataset.dt)].node_type=s.value;});
}
$('btnDiscardDraft').onclick = () => { S.draft=[]; $('draftPanel').style.display='none'; };
$('btnCommitDraft').onclick = async () => {
  const chosen=S.draft.filter((x,i)=>document.querySelector('[data-di="'+i+'"]').checked);
  if(!chosen.length) return toast('请至少勾选一个节点',true);
  try { const r=await api('/api/projects/'+S.project+'/nodes',{draft:chosen,doc_id:S.draftDocId||null});
    toast(r.message,!r.ok); if(r.ok){S.draft=[];$('draftPanel').style.display='none';await selectProject(S.project);} } catch(e){showError(e);}
};
$('btnExportObsidian').onclick = () => exportProject('obsidian');
$('btnExportMd').onclick = () => exportProject('md');
$('btnExportJson').onclick = () => exportProject('json');
function exportProject(fmt) {
  if(!S.project) return toast('请先选择项目',true);
  window.location='/api/projects/'+S.project+'/export/'+fmt;
}

/* ---------------- 附件 ---------------- */
async function loadAttachments() {
  try {
    const d = await api('/api/attachments?q=' + encodeURIComponent($('aQuery').value.trim()));
    $('attTable').innerHTML = '<thead><tr><th>文件名</th><th>所属邮件 / 合同</th><th>发件人</th><th>大小</th><th>类型</th><th>归档时间</th><th></th></tr></thead><tbody>' +
      d.items.map(r => `<tr><td class="cell-main">` +
        (pvCanPreview(r.file_name)
          ? `<button type="button" class="link-like" data-pv="${r.id}" data-pv-kind="${r.kind}" data-pv-name="${esc(r.file_name)}" title="预览">${esc(r.file_name)}</button>`
          : esc(r.file_name)) + `</td>` +
        `<td><div>${esc(cut(r.subject||'—',52))}</div><div class="cell-sub">${esc((r.received_at||'').slice(0,16))}</div></td><td>${esc(r.from_email||'—')}</td><td class="nowrap">${fsize(r.size)}</td><td>${r.kind==='contract'?'<span class="tag neutral">合同附件</span>':'<span class="tag neutral">邮件附件</span>'}</td><td class="nowrap">${esc((r.created_at||'').slice(0,16))}</td>` +
        `<td class="nowrap">` +
        (pvCanPreview(r.file_name)
          ? `<button type="button" class="btn btn-sm" data-pv="${r.id}" data-pv-kind="${r.kind}" data-pv-name="${esc(r.file_name)}">预览</button> `
          : '') +
        `<a class="btn btn-sm" href="/api/file/${r.id}?kind=${r.kind}" download>下载</a></td></tr>`).join('') + '</tbody>';
    if (!d.items.length) $('attTable').innerHTML += '<tbody><tr><td colspan="7" class="empty">暂无附件</td></tr></tbody>';
    if ($('attTabCount')) $('attTabCount').textContent = ' ' + fmt((d.items || []).length);
    if ($('attListMeta')) $('attListMeta').textContent = '共 ' + fmt((d.items || []).length) + ' 个附件 · 来自邮箱同步，只读归档，可下载';
  } catch (e) { showError(e); }
}
$('btnASearch').onclick = loadAttachments;

/* ---------------- 资料库：文档 / 邮件附件 / 回收站 三页签 ---------------- */
S.docPane = 'fil';
const DOC_PANES = { fil: 'docPaneFil', doc: 'docPaneDoc', att: 'docPaneAtt', trash: 'docPaneTrash' };

function setDocPane(pane, skipLoad) {
  S.docPane = DOC_PANES[pane] ? pane : 'fil';
  Object.keys(DOC_PANES).forEach(k => {
    const el = $(DOC_PANES[k]);
    if (el) el.hidden = k !== S.docPane;
  });
  document.querySelectorAll('.doc-tab').forEach(b => {
    const on = b.dataset.docpane === S.docPane;
    b.classList.toggle('on', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  if (skipLoad) return;
  if (S.docPane === 'att') loadAttachments();
  else if (S.docPane === 'trash') loadTrash();
  else if (S.docPane === 'fil') { if (window.loadFiling) loadFiling(); }
  else loadDocuments();
}

/* ---------------- 回收站 ---------------- */
async function loadTrashCount() {
  try {
    const d = await api('/api/trash?limit=1');
    const n = d.total || 0;
    const el = $('trashTabCount');
    if (el) el.textContent = n ? ' ' + fmt(n) : '';
    if ($('trashMeta')) {
      $('trashMeta').textContent = n
        ? '共 ' + fmt(n) + ' 条已删除记录，可随时恢复'
        : '删除的文档与收付款记录会先放这里，可随时恢复';
    }
  } catch (e) { /* 回收站计数失败不影响主流程 */ }
}

async function loadTrash() {
  const tbl = $('trashTable');
  if (!tbl) return;
  tbl.innerHTML = '<thead><tr><th>类型</th><th>名称</th><th>相关信息</th>' +
    '<th>删除时间</th><th class="nowrap">操作</th></tr></thead><tbody>' +
    '<tr><td colspan="5" class="empty">读取中…</td></tr></tbody>';
  try {
    const d = await api('/api/trash');
    const items = d.items || [];
    if ($('trashTabCount')) $('trashTabCount').textContent = items.length ? ' ' + fmt(items.length) : '';
    if ($('trashMeta')) {
      $('trashMeta').textContent = items.length
        ? '共 ' + fmt(items.length) + ' 条已删除记录，可随时恢复'
        : '回收站是空的';
    }
    tbl.innerHTML = '<thead><tr><th>类型</th><th>名称</th><th>相关信息</th>' +
      '<th>删除时间</th><th class="nowrap">操作</th></tr></thead><tbody>' +
      (items.length ? items.map(x => `<tr>
        <td><span class="tag neutral">${esc(x.kind_label)}</span></td>
        <td class="cell-main">${esc(cut(x.name, 46))}</td>
        <td class="t">${esc(x.detail || '—')}</td>
        <td class="t">${esc(String(x.deleted_at || '').replace('T', ' ').slice(0, 16))}</td>
        <td class="nowrap">
          <button class="btn btn-sm" data-trash-restore="${esc(x.kind)}:${x.id}">恢复</button>
          <button class="btn btn-sm btn-danger" data-trash-purge="${esc(x.kind)}:${x.id}">彻底删除</button>
        </td></tr>`).join('')
        : '<tr><td colspan="5" class="empty">回收站是空的。删除文档或收付款记录后会先出现在这里</td></tr>') +
      '</tbody>';
  } catch (e) {
    tbl.innerHTML = '<tbody><tr><td colspan="5" class="empty">回收站读取失败：' +
      esc(e.message || e) + '</td></tr></tbody>';
  }
}

async function trashAction(kind, id, act) {
  try {
    const r = await api('/api/trash/' + act, { kind: kind, id: +id });
    toast(r.message, !r.ok);
    if (r.ok) {
      await loadTrash();
      loadTrashCount();
      // 恢复/彻底删除都可能影响当前视图的列表
      if (S.view === 'documents') { loadDocuments(); loadAttachments(); }
      if (S.view === 'payments') { loadPayments(); if (S.payId) loadPaymentDetail(S.payId); }
    }
  } catch (e) { showError(e); }
}

if ($('trashTable')) {
  $('trashTable').addEventListener('click', async (e) => {
    const rs = e.target.closest('[data-trash-restore]');
    if (rs) {
      const [kind, id] = rs.dataset.trashRestore.split(':');
      rs.disabled = true; rs.textContent = '恢复中…';
      return trashAction(kind, id, 'restore');
    }
    const pg = e.target.closest('[data-trash-purge]');
    if (pg) {
      const [kind, id] = pg.dataset.trashPurge.split(':');
      if (!(await tdConfirm('彻底删除后无法恢复（文档还会删掉原件）。确定要继续吗？', { title: '彻底清除回收站记录', danger: true }))) return;
      return trashAction(kind, id, 'purge');
    }
  });
}
if ($('btnTrashRefresh')) $('btnTrashRefresh').onclick = () => loadTrash();
if ($('btnTrashEmpty')) $('btnTrashEmpty').onclick = async () => {
  const d = await api('/api/trash?limit=1').catch(() => ({}));
  if (!d.total) return toast('回收站已经是空的');
  if (!(await tdConfirm('清空回收站：' + d.total + ' 条记录将被彻底删除，文档原件也会被删掉。不可恢复，确定吗？', { title: '清空回收站', danger: true }))) return;
  try {
    const r = await api('/api/trash/empty', {});
    toast(r.message, !r.ok);
    await loadTrash(); loadTrashCount(); loadDocuments();
  } catch (e) { showError(e); }
};
document.querySelectorAll('.doc-tab').forEach(b => {
  b.onclick = () => setDocPane(b.dataset.docpane);
});
$('aQuery').addEventListener('keydown', e => { if (e.key === 'Enter') loadAttachments(); });

/* ---------------- 合同 / 财务 ---------------- */
async function loadRecords() {
  try {
    const [c, f] = await Promise.all([api('/api/contracts'), api('/api/finance')]);
    $('contractTable').innerHTML = '<thead><tr><th>合同名称</th><th>编号</th><th>客户</th><th>金额 ¥</th><th>签订日期</th></tr></thead><tbody>' +
      (c.items||[]).map(r => `<tr><td class="cell-main">${esc(r.title)}</td><td>${esc(r.contract_number||'—')}</td><td>${esc(r.customer||'—')}</td><td>${fmt(r.amount)}</td><td>${esc(r.signing_date||'—')}</td></tr>`).join('') + '</tbody>';
    $('financeTable').innerHTML = '<thead><tr><th>公司</th><th>金额 ¥</th><th>成本 ¥</th><th>利润 ¥</th><th>日期</th></tr></thead><tbody>' +
      (f.items||[]).map(r => `<tr><td class="cell-main">${esc(r.company_name||'—')}</td><td>${fmt(r.amount)}</td><td>${fmt(r.cost)}</td><td>${fmt(r.profit)}</td><td>${esc(r.date||'—')}</td></tr>`).join('') + '</tbody>';
  } catch (e) { showError(e); }
}

/* ---------------- 设置 ---------------- */
async function loadSettings() {
  try {
    const c = await api('/api/settings'); S.cfg = c;
    $('sImapEnabled').checked = !!c.imap.enabled; $('sHost').value = c.imap.host;
    $('sPort').value = c.imap.port; $('sDays').value = c.imap.days_back;
    $('sUser').value = c.imap.user; $('sFolder').value = c.imap.folder;
    $('sPwd').value = ''; $('sPwd').placeholder = c._password_set ? '已加密保存（留空不修改）' : '输入客户端授权码';
    $('sLocalEnabled').checked = !!c.local.enabled; $('sDataDir').value = c.local.data_dir;
    $('sMonths').value = c.local.months_back; $('sPoll').value = c.poll_minutes;
    $('sThreshold').value = c.rules.threshold;
    $('sKeywords').value = (c.rules.keywords||[]).join(', ');
    $('sSkipInline').checked = !!c.rules.skip_inline_images;
    const t = c.todo || {};
    $('sTodoEnabled').checked = t.enabled !== false;
    $('sTodoTime').value = t.daily_time || '08:30';
    $('sTodoDays').value = t.lookback_days || 30;
    $('sTodoMax').value = t.max_items || 40;
    $('sReplyDetect').value = t.reply_detection || 'loose';
    $('sTodoAll').checked = !!t.include_all_mail;
    $('sTodoCatchup').checked = t.catch_up_on_start !== false;
    $('sWebhook').value = t.webhook || '';
    if ($('sAutoTree')) $('sAutoTree').checked = t.auto_tree !== false;
    if ($('sTreeAi')) $('sTreeAi').checked = !!t.tree_use_ai;
    const mp = c.map || {};
    if ($('sAmapKey')) $('sAmapKey').value = mp.amap_key || '';
    if ($('sAmapSec')) $('sAmapSec').value = mp.amap_security || '';
    const lanMode = c._bind === '0.0.0.0';
    $('sNetBind').value = lanMode ? '0.0.0.0 · 局域网模式（已启用访问口令）' : '127.0.0.1 · 仅本机';
    $('sNetLocal').value = 'http://127.0.0.1:' + c._port + '/';
    $('sNetLan').value = lanMode ? c._lan_url : '未开启；请用「启动-局域网.bat」启动';
    $('sNetKey').value = '';
    $('netTip').textContent = '当前访问口令：' + (c._access_key_set ? '已设置（见 访问口令.txt）' : '尚未设置') +
      '。默认只监听 127.0.0.1；双击「启动-局域网.bat」后监听 0.0.0.0，同一 WiFi 下手机 / 其他电脑可访问，且必须输入访问口令（本机免口令）。若局域网设备连不上，请在 Windows 防火墙中允许 python.exe 的专用网络访问。';
    $('imapTip').textContent = '当前授权码状态：' + (c._password_set ? '已加密保存在本机，可直接使用' : '尚未设置，需先保存授权码') +
      '。网易企业邮需在网页版开启 IMAP 并生成客户端授权密码；本系统使用只读方式收取，不会把邮件标记为已读。';
    $('dataTip').textContent = '原 CRM 数据库：' + (c.legacy_db||'—') + ' · 已导入：' + (c.legacy_imported?'是':'否') +
      ' · 配置文件：' + c._config_path;
    const sm = c.smtp || {};
    $('sSmtpEnabled').checked = !!sm.enabled;
    $('sSmtpHost').value = sm.host || 'smtp.qiye.163.com';
    $('sSmtpPort').value = sm.port || 465;
    $('sSmtpUser').value = sm.user || '';
    $('sSmtpSsl').value = sm.ssl === false ? '0' : '1';
    $('smtpTip').textContent = '发送凭据与 IMAP 客户端授权码共用同一份本机加密凭据：' +
      (c._password_set ? '已设置' : '尚未设置') +
      '。默认关闭系统内发送；关闭时仍可在「一键回复」面板编辑内容，通过邮件客户端发送后手动标记已回复。';
    loadBackup();
  } catch (e) { showError(e); }
}
function imapPayload() {
  return { imap: { enabled:$('sImapEnabled').checked, host:$('sHost').value.trim(),
    port:parseInt($('sPort').value)||993, days_back:parseInt($('sDays').value)||365,
    user:$('sUser').value.trim(), folder:$('sFolder').value.trim()||'INBOX' } };
}
async function saveImap() {
  try {
    const pwd = $('sPwd').value.trim();
    const r = await api('/api/settings', imapPayload());
    if (pwd) await api('/api/password', {password:pwd});
    toast(r.message + (pwd ? '，授权码已加密保存' : ''), !r.ok);
    $('sPwd').value = ''; loadSettings();
  } catch (e) { showError(e); }
}
$('btnSaveImap').onclick = saveImap;
function smtpPayload() {
  return { smtp: {
    enabled: $('sSmtpEnabled').checked,
    host: $('sSmtpHost').value.trim() || 'smtp.qiye.163.com',
    port: parseInt($('sSmtpPort').value) || 465,
    user: $('sSmtpUser').value.trim(),
    ssl: $('sSmtpSsl').value === '1'
  } };
}
$('btnSaveSmtp').onclick = async () => {
  try { const r = await api('/api/settings', smtpPayload()); toast(r.message, !r.ok); loadSettings(); }
  catch (e) { showError(e); }
};
$('btnTestSmtp').onclick = async () => {
  const b = $('btnTestSmtp'); b.disabled = true; b.textContent = '连接中…';
  try { const r = await api('/api/test-smtp', smtpPayload().smtp); toast(r.message, !r.ok); }
  catch (e) { showError(e); }
  finally { b.disabled = false; b.textContent = '测试连接'; }
};
$('btnTestImap').onclick = async () => {
  const b = $('btnTestImap'); b.disabled = true; b.textContent = '连接中…';
  try {
    const r = await api('/api/test-imap', Object.assign(imapPayload(), {password:$('sPwd').value.trim()}));
    toast(r.message, !r.ok);
  } catch(e){ showError(e); }
  b.disabled = false; b.textContent = '测试连接';
};
$('btnSaveLocal').onclick = async () => {
  try {
    const body = {
      local: { enabled:$('sLocalEnabled').checked, data_dir:$('sDataDir').value.trim(), months_back:parseInt($('sMonths').value)||12 },
      poll_minutes: parseInt($('sPoll').value)||5,
      rules: { threshold:parseInt($('sThreshold').value)||3,
               keywords:$('sKeywords').value.split(/[,，\n]/).map(s=>s.trim()).filter(Boolean),
               skip_inline_images:$('sSkipInline').checked }
    };
    const r = await api('/api/settings', body); toast(r.message, !r.ok); loadSettings();
  } catch (e) { showError(e); }
};
$('btnSyncAll').onclick = () => doSync('all');
$('btnSyncLocal').onclick = () => doSync('local');
$('btnSyncImap').onclick = () => doSync('imap');
$('btnResetCursor').onclick = async () => { const r = await api('/api/reset-cursor', {}); toast(r.message, !r.ok); };
$('btnReanalyze').onclick = async () => {
  const b = $('btnReanalyze'); b.disabled = true; b.textContent = '识别中…';
  try { const r = await api('/api/reanalyze', {}); toast(r.message, !r.ok); refreshStatus(); }
  catch(e){ showError(e); }
  b.disabled = false; b.textContent = '按当前规则重新识别';
};
$('btnMigrate').onclick = async () => { const r = await api('/api/migrate', {force:true}); toast(r.message, !r.ok); loadSettings(); };
$('btnSaveTodo').onclick = async () => {
  try {
    const body = { todo: {
      enabled: $('sTodoEnabled').checked,
      daily_time: $('sTodoTime').value || '08:30',
      lookback_days: parseInt($('sTodoDays').value) || 30,
      max_items: parseInt($('sTodoMax').value) || 40,
      include_all_mail: $('sTodoAll').checked,
      reply_detection: $('sReplyDetect').value,
      catch_up_on_start: $('sTodoCatchup').checked,
      webhook: $('sWebhook').value.trim(),
      auto_tree: $('sAutoTree') ? $('sAutoTree').checked : true,
      tree_use_ai: $('sTreeAi') ? $('sTreeAi').checked : false
    }};
    const r = await api('/api/settings', body); toast(r.message, !r.ok); loadSettings();
  } catch (e) { showError(e); }
};
$('btnSaveKey').onclick = async () => {
  const key = $('sNetKey').value.trim();
  if (!key) return toast('请输入新口令', true);
  try { const r = await api('/api/access-key', {key}); toast(r.message, !r.ok); loadSettings(); }
  catch (e) { showError(e); }
};
$('btnPushTest').onclick = () => pushDigest($('btnPushTest'));

/* ---------------- 日志 ---------------- */
async function loadLogs() {
  try {
    const d = await api('/api/logs');
    $('logList').innerHTML = (d.items||[]).map(r => `<div class="log-line"><span class="t">${esc(r.created_at)}</span><span class="lv ${esc(r.level)}">${esc(r.level)}</span><span>${esc(r.message)}</span></div>`).join('') || '<div class="empty">暂无日志</div>';
  } catch (e) { showError(e); }
}
$('btnLogs').onclick = loadLogs;

/* ---------------- 同步 ---------------- */
async function doSync(kind) {
  try {
    const r = await api('/api/sync', {kind:kind||'all'});
    toast(r.started ? '同步已开始，可在概览查看进度' : r.message, !r.started && !!r.message);
    refreshStatus();
  } catch (e) { showError(e); }
}
$('topSync').onclick = () => doSync('all');
$('sideSync').onclick = () => doSync('all');
$('topRefresh').onclick = () => { loadView(S.view); refreshStatus(); toast('已刷新'); };
async function refreshStatus() {
  try {
    const s = await api('/api/status'); S.status = s;
    const dot = $('syncDot'), pill = $('connPill');
    dot.className = 'dot' + (s.running ? ' busy' : ((s.imap.error && s.local.error) ? ' err' : ''));
    $('syncTitle').textContent = s.running ? '正在同步邮箱…' : '邮箱同步就绪';
    $('syncSub').textContent = s.running ? (s.progress || '处理中') : (s.last_result || '等待首次同步完成');
    pill.querySelector('.dot').className = 'dot' + (s.running ? ' busy' : '');
    pill.querySelector('span:last-child').textContent = s.running ? '同步中' : (s.last_run ? '上次 ' + s.last_run.slice(11,16) : '等待同步');
  } catch (e) { /* 服务未就绪时静默 */ }
}

/* ---------------- 抽屉 / 详情栏（宽屏停靠，窄屏浮层） ----------------
   ≥1440px：作为 .app 的第三个 flex 子项停靠在右侧，列表与详情并列；
   <1440px：退化为右侧浮层 + 遮罩，Tab 循环限制在面板内。
   详情（只读）与表单（带底部操作条）共用同一个容器：showDrawer(withFoot) 决定是否显示操作条。 */
const DOCK_MQ = window.matchMedia ? window.matchMedia('(min-width:1440px)') : null;
let drawerOpener = null;
// 表格行 / 卡片没有原生焦点，靠记录"最后一次点在哪"来保证关闭后能回到触发元素
let lastPointerTarget = null;
document.addEventListener('click', function (e) { lastPointerTarget = e.target; }, true);

function drawerDocked() { return !!(DOCK_MQ && DOCK_MQ.matches); }

function drawerFocusables() {
  const root = $('drawer');
  if (!root) return [];
  return Array.prototype.slice.call(root.querySelectorAll(
    'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),' +
    'select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'
  )).filter(function (el) { return !el.closest('[hidden]'); });
}

function showDrawer(withFoot) {
  const panel = $('drawer');
  if (!panel) return;
  const wasOpen = panel.classList.contains('show');
  if (!wasOpen) {
    const ae = document.activeElement;
    drawerOpener = (ae && ae !== document.body) ? ae : (lastPointerTarget || ae);
  }
  $('drawerFoot').hidden = !withFoot;
  panel.classList.add('show');
  const docked = drawerDocked();
  $('drawerMask').classList.toggle('show', !docked);
  panel.setAttribute('aria-modal', docked ? 'false' : 'true');
  document.body.classList.toggle('drawer-overlay', !docked);
  if (!wasOpen) {
    const list = drawerFocusables();
    const target = list.filter(function (el) {
      return el.closest('#drawerBody') && /^(input|select|textarea)$/i.test(el.tagName);
    })[0] || list[0];
    if (target) { try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); } }
  }
}

function openDrawer(title, html) {
  $('drawerTitle').textContent = title;
  $('drawerBody').innerHTML = html;
  showDrawer(false);
}

function closeDrawer() {
  const panel = $('drawer');
  if (!panel || !panel.classList.contains('show')) return;
  panel.classList.remove('show');
  $('drawerMask').classList.remove('show');
  $('drawerFoot').hidden = true;
  panel.setAttribute('aria-modal', 'false');
  document.body.classList.remove('drawer-overlay');
  // 复位表单按钮：避免"新增收款"的按钮文案被下一个表单继承（原弹窗也有这个隐患）
  const ok = $('sheetOk');
  if (ok) { ok.textContent = '保存'; ok.onclick = null; }
  S.curDetail = null;
  const cur = (typeof activeTab === 'function') ? activeTab() : null;
  if (cur) cur.detail = null;
  const back = drawerOpener;
  drawerOpener = null;
  if (back && document.contains(back)) {
    // 行/卡片本身不可聚焦，临时给 -1 让它能接收焦点（不进 Tab 序列）
    if (!back.hasAttribute('tabindex') && /^(TR|DIV|TD)$/.test(back.tagName)) {
      back.setAttribute('tabindex', '-1');
    }
    try { back.focus({ preventScroll: true }); } catch (e) {}
  }
}

$('drawerClose').onclick = closeDrawer;
$('drawerMask').onclick = closeDrawer;

// 浮层模式下把 Tab 循环限制在面板内；停靠模式下不拦截（它就是页面的一部分）
$('drawer').addEventListener('keydown', function (e) {
  if (e.key !== 'Tab' || drawerDocked()) return;
  const list = drawerFocusables();
  if (!list.length) return;
  const first = list[0], last = list[list.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});

// 视口跨过断点时，同步遮罩与滚动锁，避免"停靠态残留遮罩"
if (DOCK_MQ && DOCK_MQ.addEventListener) {
  DOCK_MQ.addEventListener('change', function () {
    const open = $('drawer').classList.contains('show');
    $('drawerMask').classList.toggle('show', open && !drawerDocked());
    $('drawer').setAttribute('aria-modal', (open && !drawerDocked()) ? 'true' : 'false');
    document.body.classList.toggle('drawer-overlay', open && !drawerDocked());
  });
}

async function openInquiry(id) {
  openDrawer('询盘详情', '<div class="empty">加载中…</div>');
  try {
    const r = await api('/api/inquiries/' + id); if (!r.ok) { toast(r.message, true); return; }
    const d = r.item;
    S.curInquiry = d;                      // M7：报价 / 合同草稿要用
    noteDetail('inquiry', +id, d.subject);
    const meta = (k,v) => `<div class="meta"><div class="k">${k}</div><div class="v">${esc(v||'—')}</div></div>`;
    const atts = (d.attachments||[]).map(a => `<div class="att-item"><div class="fi">${esc((a.file_name||'?').split('.').pop().slice(0,3).toUpperCase())}</div><div class="fn">` +
      (pvCanPreview(a.file_name)
        ? `<button type="button" class="link-like" data-pv="${a.id}" data-pv-kind="attachment" data-pv-name="${esc(a.file_name)}" title="预览">${esc(a.file_name)}</button>`
        : esc(a.file_name)) + ` <span class="hint">· ${fsize(a.size)}</span></div><a class="btn btn-sm" href="/api/file/${a.id}?kind=attachment" download>下载</a></div>`).join('') || '<div class="empty" style="padding:18px">这封邮件没有附件</div>';
    const statusOpts = Object.entries(STATUS).map(([k,[t]]) => `<option value="${k}"${k===d.status?' selected':''}>${t}</option>`).join('');
    const custOpts = '<option value="">未关联</option>' + (d.customers||[]).map(c => `<option value="${c.id}"${c.id===d.customer_id?' selected':''}>${esc(c.company_name)}</option>`).join('');
    openDrawer('询盘 #' + d.id, `
      <div class="detail-title">${esc(d.subject)}</div>
      <div class="doc-inline-actions"><button class="btn btn-primary btn-sm" data-upload-inq="${d.id}" data-upload-cust="${d.customer_id||''}" data-upload-cat="quotation">⬆ 上传本询盘相关文档</button><span class="hint">规格书 / 报价单 / 图纸会关联到这封询盘与客户</span></div>
      <div>${tagStatus(d.status)} ${tagSource(d.source)} <span class="tag neutral">识别分 ${d.score}</span> ${d.replied ? '<span class="tag success">已回复</span>' : '<span class="tag warn">待回复</span>'}</div>
      <div class="meta-grid">
        ${meta('发件人', (d.from_name||'—') + ' <' + (d.from_email||'') + '>')}
        ${meta('收件时间', d.received_at)}
        ${meta('收件人', d.to_addr)}
        ${meta('所在文件夹', d.folder)}
        ${meta('识别公司', d.company)}
        ${meta('国家 / 地区', d.country)}
        ${meta('电话', d.phone)}
        ${meta('产品关键词', d.products)}
        ${meta('关联客户', d.customer)}
        ${meta('命中规则', d.hits)}
      </div>
      <div class="sec-title">操作</div>
      <div class="filters" style="margin-bottom:6px">
        <select class="select" id="dStatus">${statusOpts}</select>
        <select class="select" id="dCustomer" style="max-width:230px">${custOpts}</select>
        <button class="btn btn-primary btn-sm" id="dSave">保存变更</button>
        ${d.customer_id ? `<button class="btn btn-sm" id="dOpenCust">查看客户</button>` : ''}
        ${d.raw_path ? `<a class="btn btn-sm" href="/api/file/${d.id}?kind=raw" download>下载原始邮件 .eml</a>` : ''}
        <button class="btn btn-sm" id="dAddTodo">生成回复待办</button>
        <button class="btn btn-sm btn-primary" id="dQuote">生成报价单</button>
        <button class="btn btn-sm" id="dContract">生成合同草稿</button>
      </div>
      <div class="sec-title">邮件内容简述（自动提取）</div>
      <div class="body-text" style="max-height:none">${esc((d.summary && d.summary.summary) || '（无简述）')}</div>
      ${(d.summary && d.summary.points || []).length ? `<div style="margin-top:9px">${(d.summary.points || []).map(p => `<div class="att-item"><div class="fn">${esc(p)}</div></div>`).join('')}</div>` : ''}
      <div class="sec-title">附件（${(d.attachments||[]).length}）</div>${atts}
      <div class="sec-title">邮件正文</div><div class="body-text">${esc(d.body_text || '（无正文）')}</div>
      <div class="sec-title">备注</div><textarea class="input textarea" id="dNotes" rows="3" placeholder="记录报价、跟进情况…">${esc(d.notes||'')}</textarea>
      <div style="margin-top:10px"><button class="btn btn-primary btn-sm" id="dSaveNotes">保存备注</button></div>`);
    $('dSave').onclick = async () => {
      try { const rr = await api('/api/inquiry/update', {id:d.id, status:$('dStatus').value, customer_id:parseInt($('dCustomer').value)||null}); toast(rr.message,!rr.ok); openInquiry(d.id); loadView(S.view); } catch(e){showError(e);}
    };
    $('dSaveNotes').onclick = async () => {
      try { const rr = await api('/api/inquiry/update', {id:d.id, notes:$('dNotes').value}); toast(rr.message,!rr.ok); } catch(e){showError(e);}
    };
    $('dAddTodo').onclick = async () => {
      try {
        const sm = d.summary || {};
        const rr = await api('/api/todo/add', {
          title: '回复 ' + (d.customer || d.company || d.from_name || d.from_email) + '：' + d.subject,
          kind: 'reply', priority: d.score >= 8 ? 'high' : 'normal',
          due_date: todayStr(), summary: sm.summary || '',
          detail: (sm.summary || '') + '\n要点：' + (sm.points || []).join('；'),
          customer_id: d.customer_id || null, inquiry_id: d.id,
          from_email: d.from_email, subject: d.subject});
        toast(rr.message, !rr.ok); refreshTodoBadge(); openInquiry(d.id);
      } catch (e) { showError(e); }
    };
    if ($('dOpenCust')) $('dOpenCust').onclick = () => { closeDrawer(); openCustomer(d.customer_id); };
  } catch (e) { showError(e); }
}

async function openCustomer(id) {
  openDrawer('客户档案', '<div class="empty">加载中…</div>');
  try {
    const r = await api('/api/customers/' + id); if (!r.ok) { toast(r.message,true); return; }
    const d = r.item;
    noteDetail('customer', +id, d.company_name);
    const f = (k,l,v) => `<label class="field"><span>${l}</span><input class="input" data-k="${k}" value="${esc(v||'')}"></label>`;
    openDrawer(esc(d.company_name), `
      <div class="detail-title">${esc(d.company_name)}</div>
      ${(d.merged_names_list && d.merged_names_list.length)
        ? `<div class="merged-alias">曾用名：${d.merged_names_list.map(x => `<span class="tag neutral">${esc(x)}</span>`).join(' ')}</div>` : ''}
      <div class="doc-inline-actions"><button class="btn btn-primary btn-sm" onclick="closeDrawer();openFilingFor({customer_id:${d.id}})">打开客户文件夹</button><button class="btn btn-sm" data-upload-cust="${d.id}" data-upload-cat="contract_original">零散上传</button><span class="hint">按项目和 4P1O 分好的抽屉；没关联文件夹的先选一下</span></div>
      <div><span class="tag neutral">${({legacy:'原系统导入',manual:'手动创建',mail_discover:'邮箱发现',excel:'Excel 导入'})[d.source]||'询盘自动建档'}</span> <span class="tag ${d.status==='active'?'success':'neutral'}">${d.status==='active'?'活跃客户':esc(d.status)}</span> ${tagLevel(d.importance)} ${tagType(d.entity_type)} <span class="tag neutral">${esc(STAGE[d.stage]||'线索')}</span></div>
      <div class="sec-title">客户重要级别</div>
      <div class="level-picker" id="levelPicker">
        <button type="button" data-lv="A" class="lv-a${d.importance==='A'?' on':''}">A 重点客户</button>
        <button type="button" data-lv="B" class="${d.importance==='B'?'on':''}">B 常规客户</button>
        <button type="button" data-lv="C" class="lv-c${d.importance==='C'?' on':''}">C 观察客户</button>
      </div>
      <div class="hint" style="margin-top:7px">系统建议：${esc(d.importance_suggested || '—')}（按询盘数、近 90 天活跃度、附件数、合同与财务金额计算；手动标记后不再被自动覆盖）</div>
      <input type="hidden" data-k="importance" id="cLevelInput" value="${esc(d.importance || 'B')}">
      <label class="field" style="margin-top:10px"><span>级别备注（例如：年度框架客户 / 需重点跟进）</span><input class="input" data-k="importance_note" value="${esc(d.importance_note || '')}"></label>
      <div class="sec-title">客户类型 <span class="hint">自动判定可能不准，可手动改</span></div>
      <div class="type-picker" id="typePicker" role="group" aria-label="客户类型">
        ${Object.entries(ETYPE).map(([k, v]) => `<button type="button" data-et="${k}" aria-pressed="false">${esc(v[0])}</button>`).join('')}
      </div>
      <div class="hint" id="typeHint" style="margin-top:6px">—</div>
      <input type="hidden" data-k="entity_type" id="cTypeInput" value="${esc(d.entity_type || 'unknown')}">
      <div class="sec-title">重复与合并 <span class="hint">同一家公司的多条记录可以并成一条</span></div>
      <div id="dupBox" class="dup-box"><div class="hint">正在比对其它客户…</div></div>
      <div class="merge-bar">
        <button type="button" class="btn btn-sm" id="cMergeInto">合并到其他客户…</button>
        <span class="hint">把自己的记录并入另一个档案；询盘、待办、合同、项目会一并转移</span>
      </div>
      <div class="sec-title">客户背景画像</div>
      <div class="profile-grid">
        <label><span>官网 / 域名</span><input class="input" id="pf_website" value="${esc((d.profile&&d.profile.website)||d.website||'')}"></label>
        <label><span>行业 / 主营</span><input class="input" id="pf_industry" value="${esc((d.profile&&d.profile.industry)||'')}"></label>
        <label><span>公司规模</span><input class="input" id="pf_company_size" value="${esc((d.profile&&d.profile.company_size)||'')}"></label>
        <label><span>业务类型</span><input class="input" id="pf_business_type" value="${esc((d.profile&&d.profile.business_type)||'')}"></label>
        <label><span>采购特点</span><input class="input" id="pf_purchase_pattern" value="${esc((d.profile&&d.profile.purchase_pattern)||'')}"></label>
        <label><span>来源渠道</span><input class="input" id="pf_source_channel" value="${esc((d.profile&&d.profile.source_channel)||d.source||'')}"></label>
        <label><span>付款 / 资信备注</span><input class="input" id="pf_credit_note" value="${esc((d.profile&&d.profile.credit_note)||'')}"></label>
        <label><span>风险等级</span><select class="select" id="pf_risk_level"><option value="normal">正常</option><option value="watch">关注</option><option value="high">高风险</option></select></label>
      </div>
      <label class="field" style="margin-top:10px"><span>客户背景摘要（自动线索 + 人工补充）</span><textarea class="input textarea" id="pf_background" rows="3">${esc((d.profile&&d.profile.background)||d.background||'')}</textarea></label>
      <div class="filters" style="margin-top:8px">
        <select class="select" id="pf_entity_type">${Object.entries(ETYPE).map(([k,v])=>`<option value="${k}"${k===(d.entity_type||'unknown')?' selected':''}>${v[0]}</option>`).join('')}</select>
        <select class="select" id="pf_stage">${Object.entries(STAGE).map(([k,v])=>`<option value="${k}"${k===(d.stage||'lead')?' selected':''}>${v}</option>`).join('')}</select>
        <input class="input" id="pf_next_action" placeholder="下一步行动" value="${esc(d.next_action||'')}">
        <button class="btn btn-primary btn-sm" id="pfSave">保存画像</button>
        <button class="btn btn-sm" id="pfVerify">联网核验</button>
      </div>
      <div class="hint" id="pfVerifyInfo">${esc((d.profile&&d.profile.verify_summary)||'尚未联网核验；核验只访问客户域名公开首页，不上传任何业务数据')}</div>
      <div class="grid-2" style="margin-top:18px;gap:12px">
        ${f('company_name','公司名称',d.company_name)}${f('contact_person','联系人',d.contact_person)}
        <label class="field email-field"><span>邮箱</span>
          <div class="email-row">
            <input class="input" data-k="email" id="cEmail" list="cEmailList"
                   value="${esc(d.email||'')}" placeholder="name@company.com" autocomplete="off">
            <button type="button" class="btn btn-sm" id="cEmailPick" aria-expanded="false">常用邮箱</button>
            <datalist id="cEmailList"></datalist>
          </div>
          <div class="email-pop" id="cEmailPop" hidden></div>
        </label>${f('phone','电话',d.phone)}
        ${f('mobile','手机',d.mobile)}${f('country','国家 / 地区',d.country)}
        ${f('position','职位',d.position)}${f('website','网站',d.website)}
        ${f('address','地址',d.address)}${f('category','分类',d.category)}
      </div>
      <label class="field" style="margin-top:12px"><span>备注</span><textarea class="input textarea" data-k="notes" rows="2">${esc(d.notes||'')}</textarea></label>
      <div style="margin-top:12px"><button class="btn btn-primary btn-sm" id="cSave">保存客户资料</button></div>
      <div class="sec-title">添加跟进记录</div>
      <div class="filters"><input class="input" id="fuContent" placeholder="跟进内容…"><input class="input" id="fuMethod" placeholder="方式（邮件/电话/微信）" style="max-width:150px"><input class="input" id="fuNext" placeholder="下一步行动" style="max-width:170px"><select class="select" id="fuStage">${Object.entries(STAGE).map(([k,v])=>`<option value="${k}"${k===(d.stage||'lead')?' selected':''}>${v}</option>`).join('')}</select><button class="btn btn-primary btn-sm" id="fuAdd">添加</button></div>
      <div class="sec-title">跟进历史（${(d.follow_ups||[]).length}）</div>
      ${(d.follow_ups||[]).map(x=>`<div class="att-item"><div class="fn"><b>${esc(x.follow_up_time||'')}</b> · ${esc(x.method||'')}　${esc(x.content||'')}</div></div>`).join('') || '<div class="empty" style="padding:16px">暂无跟进记录</div>'}
      <div class="sec-title">关联询盘（${(d.inquiries||[]).length}）</div>
      ${(d.inquiries||[]).map(x=>`<div class="att-item"><div class="fn">${esc(x.subject)}</div><span class="hint">${esc((x.received_at||'').slice(0,10))}</span><button class="btn btn-sm" data-inq2="${x.id}">查看</button></div>`).join('') || '<div class="empty" style="padding:16px">暂无关联询盘</div>'}
      <div class="sec-title">合同（${(d.contracts||[]).length}）· 财务（${(d.finance||[]).length}）</div>
      ${(d.contracts||[]).map(x=>`<div class="att-item"><div class="fn">${esc(x.title)}</div><span class="hint">¥${fmt(x.amount)}</span></div>`).join('') || '<div class="hint">无合同记录</div>'}
      <div class="sec-title">关联待办（${(d.todos||[]).length}）</div>
      ${(d.todos||[]).map(x=>`<div class="att-item"><div class="fn">${esc(x.title)}</div><span class="hint">${esc(x.due_date||'')}</span><button class="btn btn-sm" data-todo2="${x.id}">查看</button></div>`).join('') || '<div class="hint">暂无关联待办</div>'}
      <div class="sec-title">客户时间线（${(d.timeline||[]).length}）</div>
      <div class="timeline">${(d.timeline||[]).map(x=>`<div class="tl-item"><div class="tl-t">${esc(x.ts)} · ${esc(x.kind)}</div><div class="tl-c"><b>${esc(x.title)}</b>　${esc(x.summary||'')}</div></div>`).join('') || '<div class="hint">暂无活动记录</div>'}</div>
      <div class="sec-title">关联项目（${(d.projects||[]).length}）</div>
      ${(d.projects||[]).map(x=>`<div class="att-item"><div class="fn">${esc(x.name)}</div><span class="hint">${esc(x.stage||'')}</span><button class="btn btn-sm" data-proj2="${x.id}">打开知识树</button></div>`).join('') || '<div class="hint">暂无关联项目</div>'}
      <div class="sec-title">实体识别证据</div>
      <div class="hint">类型：${esc(d.type_label||'待判定')} · 统计：询盘 ${((d.stats||{}).inquiries)||0} / 跟进 ${((d.stats||{}).follow_ups)||0} / 附件 ${((d.stats||{}).attachments)||0} / 财务 ¥${fmt(((d.stats||{}).amount)||0)}</div>
      <div class="hint" style="margin-top:6px">识别证据：物流词 ${esc((((d.type_evidence_parsed||{}).logistics)||[]).join('、')||'无')}；客户词 ${esc((((d.type_evidence_parsed||{}).buyer)||[]).join('、')||'无')}</div>
    `);
    document.querySelectorAll('#levelPicker button').forEach(b => b.onclick = () => {
      $('cLevelInput').value = b.dataset.lv;
      document.querySelectorAll('#levelPicker button').forEach(x => x.classList.toggle('on', x === b));
    });
    initEmailPicker(d);
    loadDuplicates(+id);
    const mi = $('cMergeInto');
    if (mi) mi.onclick = () => openMergePicker(+id, d.company_name);
    bindTypePicker($('drawerBody'),
      d.entity_type || 'unknown',
      { auto: d.entity_type || 'unknown', confidence: d.type_confidence,
        evidence: d.type_evidence });
    $('cSave').onclick = async () => {
      const body = {id:d.id}; document.querySelectorAll('#drawerBody [data-k]').forEach(i => body[i.dataset.k] = i.value.trim());
      try { const rr = await api('/api/customer/update', body); toast(rr.message,!rr.ok); openCustomer(d.id); } catch(e){showError(e);}
    };
    $('pf_risk_level').value = (d.profile && d.profile.risk_level) || d.risk_level || 'normal';
    $('pfSave').onclick = async () => {
      const ids=['website','industry','company_size','business_type','purchase_pattern','source_channel','credit_note','risk_level','background'];
      const body={customer_id:d.id}; ids.forEach(k=>body[k]=$('pf_'+k).value.trim());
      try {
        const r1=await api('/api/customer/profile',body);
        const r2=await api('/api/customer/update',{id:d.id,entity_type:$('pf_entity_type').value,
          stage:$('pf_stage').value,next_action:$('pf_next_action').value.trim(),
          website:$('pf_website').value.trim(),background:$('pf_background').value.trim()});
        toast(r1.message+' / '+r2.message,!r1.ok||!r2.ok); openCustomer(d.id);
      } catch(e){showError(e);}
    };
    $('pfVerify').onclick = async () => {
      const b=$('pfVerify'); b.disabled=true; b.textContent='核验中…';
      try { const r=await api('/api/entity/verify',{id:d.id});
        $('pfVerifyInfo').textContent = r.ok ? ('核验结果：'+(r.title||'无标题')+' / '+(r.description||'无简介')) : r.message;
        toast(r.message,!r.ok);
      } catch(e){showError(e);} b.disabled=false; b.textContent='联网核验';
    };
    $('fuAdd').onclick = async () => {
      const content = $('fuContent').value.trim(); if (!content) return toast('请填写跟进内容', true);
      try { const rr = await api('/api/followup/add', {customer_id:d.id, content,
        method:$('fuMethod').value.trim()||'邮件', channel:$('fuMethod').value.trim()||'邮件',
        next_action:$('fuNext').value.trim(), stage:$('fuStage').value, direction:'out'});
        toast(rr.message,!rr.ok); openCustomer(d.id); } catch(e){showError(e);}
    };
    document.querySelectorAll('#drawerBody [data-inq2]').forEach(b => b.onclick = () => { closeDrawer(); openInquiry(b.dataset.inq2); });
    document.querySelectorAll('#drawerBody [data-todo2]').forEach(b => b.onclick = () => { closeDrawer(); openTodo(b.dataset.todo2); });
    document.querySelectorAll('#drawerBody [data-proj2]').forEach(b => b.onclick = () => {
      closeDrawer(); go('knowledge'); S.project=parseInt(b.dataset.proj2); selectProject(S.project);
    });
  } catch (e) { showError(e); }
}

/* ---------------- 邮件整编：分组分层 ---------------- */
const MD_CAT = {inquiry:'真正询盘', transactional:'事务性工作邮件', other:'其他往来'};
S.mdData = null; S.mdExpandAll = false;

function mdFilters() {
  return { q: $('mdQuery').value.trim().toLowerCase(), cat: $('mdCat').value,
           type: $('mdType').value, reviewed: $('mdReviewed').checked };
}
async function loadMailDigest() {
  try {
    const d = await api('/api/maildigest');
    if (!d.ok) {
      $('mdGroups').innerHTML = `<div class="md-empty">还没有整编过邮件。整编会把已收的邮件按客户分组、去掉广告，第一次要等一会儿。<div style="margin-top:12px"><button class="btn btn-primary" id="mdRunNow">现在整编</button></div></div>`;
      $('mdRunNow').onclick = () => $('mdRebuild').click();
      return;
    }
    S.mdData = d;
    $('mdGenerated').textContent = '生成于 ' + esc(d.generated_at || '') + ' · 逐封人工复核 ' + fmt(d.overrides || 0) + ' 封';
    $('navDigest').textContent = d.counts && d.counts.inquiry ? d.counts.inquiry : '';
    $('mdStats').innerHTML = [
      ['邮件总数', d.total_mails, ''], ['保留归档', d.kept, 'ok'],
      ['广告已忽略', d.ignored_ads, 'warn'], ['真正询盘', (d.counts||{}).inquiry||0, 'ok'],
      ['事务性邮件', (d.counts||{}).transactional||0, ''], ['分组数', d.groups.length, '']
    ].map(([k,v,c]) => `<div class="md-stat ${c}"><b>${fmt(v)}</b><span>${k}</span></div>`).join('');
    $('mdHint').textContent = `广告 / 营销 / 系统通知共 ${d.ignored_ads} 封已直接忽略，不纳入下方结果；每组内按类别分节。`;
    renderMdGroups();
  } catch (e) { showError(e); }
}

function renderMdGroups() {
  const d = S.mdData; if (!d) return;
  const f = mdFilters();
  const shown = [];
  for (const g of d.groups) {
    if (f.type && g.type !== f.type) continue;
    const sections = {};
    let n = 0;
    for (const cat of ['inquiry','transactional','other']) {
      let items = g.sections[cat] || [];
      if (f.cat && cat !== f.cat) items = [];
      if (f.reviewed) items = items.filter(x => x.reviewed);
      if (f.q) items = items.filter(x => [x.subject,x.from_name,x.from_email,x.excerpt,x.reason,g.name]
        .some(v => String(v||'').toLowerCase().includes(f.q)));
      sections[cat] = items; n += items.length;
    }
    if (n) shown.push({g, sections, n});
  }
  if (!shown.length) {
    $('mdGroups').innerHTML = '<div class="md-empty">没有符合筛选条件的邮件。可清空搜索词或切换类别。</div>';
    return;
  }
  $('mdGroups').innerHTML = shown.map((x, i) => {
    const g = x.g, counts = g.counts || {};
    const secs = ['inquiry','transactional','other'].map(cat => {
      const items = x.sections[cat]; if (!items.length) return '';
      return `<div class="md-sec"><div class="md-sect ${cat}">${MD_CAT[cat]} <em>· ${items.length} 封</em></div>` +
        items.map(it => `<div class="md-item" data-mail="${it.id}">
          <div class="md-top"><span class="md-cat ${cat}">${MD_CAT[cat]}</span>
            <span class="md-sub">${esc(it.subject || '(无主题)')}</span>
            <span class="md-date">${esc((it.date||'').slice(0,16))}</span></div>
          <div class="md-ex">${esc(it.excerpt || '（无正文摘要）')}</div>
          <div class="md-meta"><span>发件人 ${esc(it.from_name || it.from_email || '—')}</span>
            <span>附件 ${(it.attachments||[]).length} 个</span>
            <span>分组 ${esc(g.name)}</span>
            ${it.reviewed ? '<span class="rv">人工复核</span>' : ''}
            <span>ID ${it.id}</span></div></div>`).join('') + '</div>';
    }).join('');
    const open = S.mdExpandAll || (i < 5 && !f.q && !f.cat && !f.type) || shown.length <= 3;
    return `<div class="md-group ${open ? 'open' : ''}" data-gi="${i}">
      <div class="md-gh"><span class="md-caret">▶</span>
        <span class="tag neutral">${g.type==='project'?'项目':'公司'}</span>
        <h3>${esc(g.name)}</h3>
        <span class="md-num">共 ${x.n} 封 · 询盘 ${counts.inquiry||0} · 事务 ${counts.transactional||0}</span></div>
      <div class="md-gb">${secs}</div></div>`;
  }).join('');
  $('mdGroups').querySelectorAll('.md-gh').forEach(h => h.onclick = () =>
    h.parentElement.classList.toggle('open'));
  $('mdGroups').querySelectorAll('[data-mail]').forEach(el => el.onclick = () => openMailDetail(el.dataset.mail));
}

async function openMailDetail(id) {
  openDrawer('邮件详情 · #' + id, '<div class="empty">加载中…</div>');
  try {
    const d = await api('/api/maildigest/detail?id=' + id);
    if (!d.ok) { toast(d.message, true); return; }
    const meta = (k,v) => `<div class="meta"><div class="k">${k}</div><div class="v">${esc(v||'—')}</div></div>`;
    const atts = (d.attachments||[]).map(a =>
      `<div class="att-item"><div class="fn">${esc(a.file_name)}</div><span class="hint">${fsize(a.size)}</span>
       <a class="btn btn-sm" href="/api/file/${a.id}?kind=attachment" download>下载</a></div>`).join('') || '<div class="hint">无附件</div>';
    const body = esc(d.body_text || '（无正文）').replace(/\n/g, '<br>');
    openDrawer('邮件详情 · #' + id, `
      <div class="detail-title">${esc(d.subject || '(无主题)')}</div>
      <div style="margin:8px 0 14px"><span class="md-cat ${esc(d.mail_category)}">${esc(d.category_label)}</span>
        <span class="tag neutral">${esc(d.mail_group||'未分组')}</span>
        <span class="tag neutral">${esc(d.folder||'')}</span></div>
      <div class="meta-grid">
        ${meta('收件时间', d.received_at)} ${meta('发件人', (d.from_name||'') + ' <' + (d.from_email||'') + '>')}
        ${meta('收件人', d.to_addr)} ${meta('判定置信度', d.mail_confidence)}
      </div>
      <div class="sec-title">判定依据（逐封通读完整正文）</div>
      <div class="digest-pre" style="white-space:pre-wrap">${esc(d.mail_reason||'—')}</div>
      <div class="sec-title">完整正文</div>
      <div class="body-text" style="max-height:340px;overflow:auto">${body}</div>
      <div class="sec-title">附件（${(d.attachments||[]).length}）</div>${atts}
      <div style="margin-top:12px">${d.raw_path ? `<a class="btn btn-sm" href="/api/file/${d.id}?kind=raw" download>下载原始邮件 .eml</a>` : ''}</div>
    `);
  } catch (e) { showError(e); }
}

$('mdSearch').onclick = renderMdGroups;
$('mdQuery').addEventListener('input', () => { clearTimeout(S.mdTimer); S.mdTimer = setTimeout(renderMdGroups, 220); });
['mdCat','mdType','mdReviewed'].forEach(id => $(id).addEventListener('change', renderMdGroups));
$('mdExpand').onclick = () => { S.mdExpandAll = true; renderMdGroups(); };
$('mdCollapse').onclick = () => { S.mdExpandAll = false;
  document.querySelectorAll('#mdGroups .md-group').forEach(g => g.classList.remove('open')); };
$('mdXlsx').onclick = () => window.open('/api/maildigest.xlsx');
$('mdHtml').onclick = () => window.open('/api/maildigest.html');
$('mdMarkdown').onclick = () => window.open('/api/maildigest.md');
$('mdRebuild').onclick = async () => {
  toast('正在逐封重读正文，请稍候…');
  try { const r = await api('/api/maildigest/rebuild', {}); toast(r.message, !r.ok); loadMailDigest(); }
  catch (e) { showError(e); }
};

/* ---------------- 一键回复：自动带入上下文，消除多平台切换 ---------------- */
async function openCompose(id) {
  openDrawer('一键回复', '<div class="empty">正在载入上下文…</div>');
  try {
    const d = await api('/api/compose?id=' + id);
    if (!d.ok) { toast(d.message, true); return; }
    S.compose = d;
    const c = d.customer || {}, src = d.source || {};
    const meta = (k, v) => `<div class="meta"><div class="k">${k}</div><div class="v">${esc(v || '—')}</div></div>`;
    const li = (t, s) => `<div class="compose-line"><span class="compose-line-t">${esc(t)}</span><span class="hint">${esc(s || '')}</span></div>`;
    const timeline = (d.timeline || []).map(x => li(x.subject, (x.received_at || '').slice(0, 16) + (x.replied ? ' · 已回复' : ''))).join('') || '<div class="hint">暂无往来</div>';
    const quotes = (d.quotes || []).map(x => li(x.subject, (x.received_at || '').slice(0, 16))).join('') || '<div class="hint">暂无报价记录</div>';
    const todos = (d.todos || []).map(x => li(x.title, (x.due_date || '') + ' · ' + (x.priority || ''))).join('') || '<div class="hint">无未完成待办</div>';
    const atts = (d.attachments || []).map(a => `<label class="chk"><input type="checkbox" data-cpatt="${a.id}" checked><span>${esc(a.file_name)}</span></label>`).join('') || '<div class="hint">无附件</div>';
    const tpls = (d.templates || []).map((t, i) => `<button class="btn btn-sm" data-cptpl="${i}">${esc(t.label)}</button>`).join('');
    const st = d.smtp_ready
      ? `<div class="compose-status ok">系统内发送已就绪：${esc(d.smtp.user)}。发送后自动回写询盘状态与待办。</div>`
      : '<div class="compose-status warn">系统内发送未启用。仍可编辑回复，用「打开邮件客户端」或「复制内容」发送，再点「已发送，标记回复」同步状态。</div>';
    openDrawer('回复 · ' + esc((src.subject || '').slice(0, 38)), `
      ${st}
      <label class="field"><span>收件人</span><input class="input" id="cpTo" value="${esc(d.to)}"></label>
      <div class="grid-2" style="gap:10px;margin-top:8px">
        <label class="field"><span>抄送</span><input class="input" id="cpCc" value=""></label>
        <label class="field"><span>主题</span><input class="input" id="cpSubject" value="${esc(d.subject)}"></label>
      </div>
      <div class="sec-title">上下文（自动带入，无需切换系统）</div>
      <details class="compose-ctx" open><summary>客户、往来、报价与待办 · 点击收起</summary>
        <div class="compose-ctx-body">
          <div class="meta-grid">
            ${meta('客户', c.name)} ${meta('重要级别', c.level)} ${meta('国家', c.country)} ${meta('阶段', STAGE[c.stage] || '线索')}
            ${meta('联系人', c.contact)} ${meta('客户背景', c.background)}
          </div>
          <div class="sec-title">往来时间线（${(d.timeline || []).length}）</div>${timeline}
          <div class="sec-title">历史报价（${(d.quotes || []).length}）</div>${quotes}
          <div class="sec-title">未完成待办（${(d.todos || []).length}）</div>${todos}
        </div>
      </details>
      <div class="sec-title">常用语（点击插入正文）</div>
      <div class="compose-tpls">${tpls}</div>
      <div class="sec-title">引用与附件</div>
      <label class="chk"><input type="checkbox" id="cpQuote" checked> 附上下方原始邮件引用</label>
      <div class="compose-atts">${atts}</div>
      <div class="sec-title">正文</div>
      <textarea class="input textarea" id="cpBody" rows="12">${esc(d.body)}</textarea>
      <div class="compose-actions">
        <button class="btn btn-primary" id="cpSend">发送并同步状态</button>
        <button class="btn" id="cpMailto">打开邮件客户端</button>
        <button class="btn" id="cpCopy">复制内容</button>
        <button class="btn" id="cpMark">已发送，标记回复</button>
      </div>
      <div class="hint" id="cpHint" style="margin-top:8px">系统不会自动发送邮件；所有发送都由你确认。</div>
    `);
    const payload = () => ({
      id: d.inquiry_id, to: $('cpTo').value.trim(), cc: $('cpCc').value.trim(),
      subject: $('cpSubject').value.trim(), body: $('cpBody').value,
      in_reply_to: d.in_reply_to || '',
      attachment_ids: [...document.querySelectorAll('[data-cpatt]:checked')].map(x => parseInt(x.dataset.cpatt))
    });
    $('cpQuote').onchange = () => {
      const base = d.body.replace(d.quote_block, '');
      $('cpBody').value = $('cpQuote').checked ? base + d.quote_block : base;
    };
    document.querySelectorAll('[data-cptpl]').forEach(b => b.onclick = () => {
      const t = d.templates[parseInt(b.dataset.cptpl)];
      const name = (c.contact || src.from || 'Sir/Madam').split('<')[0].trim() || 'Sir/Madam';
      $('cpBody').value = t.text.replace(/\{name\}/g, name) + ($('cpQuote').checked ? d.quote_block : '');
    });
    $('cpCopy').onclick = async () => {
      try { await navigator.clipboard.writeText($('cpBody').value); toast('正文已复制'); }
      catch (e) { $('cpBody').select(); document.execCommand('copy'); toast('正文已复制'); }
    };
    $('cpMailto').onclick = () => {
      const p = payload();
      window.location.href = 'mailto:' + encodeURIComponent(p.to) + '?subject=' +
        encodeURIComponent(p.subject) + '&body=' + encodeURIComponent(p.body.slice(0, 1800));
      $('cpHint').textContent = '已尝试打开系统邮件客户端；发送完成后请点「已发送，标记回复」同步状态。';
    };
    $('cpSend').onclick = async () => {
      const btn = $('cpSend'); btn.disabled = true; btn.textContent = '发送中…';
      try {
        const r = await api('/api/compose/send', payload());
        toast(r.message, !r.ok);
        if (r.ok) { closeDrawer(); loadView(S.view); refreshTodoBadge(); }
        else $('cpHint').textContent = r.message;
      } catch (e) { showError(e); }
      finally { btn.disabled = false; btn.textContent = '发送并同步状态'; }
    };
    $('cpMark').onclick = async () => {
      try {
        const r = await api('/api/compose/mark', payload());
        toast(r.message, !r.ok);
        if (r.ok) { closeDrawer(); loadView(S.view); refreshTodoBadge(); }
      } catch (e) { showError(e); }
    };
  } catch (e) { showError(e); }
}

/* ---------------- 表单抽屉（原弹窗，M3 起统一为右侧抽屉） ----------------
   openSheet() 只做两件事：显示底部操作条、打开面板。
   标题 / 正文 / 按钮文案 / 提交逻辑仍由调用方直接写 #drawerTitle / #drawerBody / #sheetOk，
   因此 6 个表单的字段、校验与接口调用一行未改。 */
function openSheet(){ showDrawer(true); }
$('sheetCancel').onclick = function () { closeDrawer(); };
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeDrawer(); });

/* ---------------- 全局搜索：一次检索，结果直达 ---------------- */
(function initGlobalSearch() {
  const gs = $('globalSearch'), gr = $('globalResults');
  if (!gs || !gr) return;
  let timer;
  const close = () => gr.classList.remove('show');
  gs.addEventListener('input', () => {
    clearTimeout(timer);
    const q = gs.value.trim();
    if (!q) { close(); return; }
    timer = setTimeout(async () => {
      try {
        const d = await api('/api/search?q=' + encodeURIComponent(q));
        gr.innerHTML = d.groups.length
          ? d.groups.map(g => `<div class="gs-group"><div class="gs-label">${esc(g.label)}</div>` +
              g.items.map(it => `<button class="gs-item" data-gsk="${g.kind}" data-gsid="${it.id}" data-gssub="${esc(it.sub || '')}"><span class="gs-title">${esc(it.title || '')}</span><span class="gs-sub">${esc(it.sub || it.extra || '')}</span></button>`).join('') + '</div>').join('')
          : '<div class="gs-empty">没有匹配结果</div>';
        gr.classList.add('show');
        gr.querySelectorAll('[data-gsk]').forEach(b => b.onclick = () => {
          const kind = b.dataset.gsk, iid = parseInt(b.dataset.gsid), sub = b.dataset.gssub || '';
          close(); gs.value = '';
          if (kind === 'mail') { closeDrawer(); go('inquiries'); openInquiry(iid); }
          else if (kind === 'customer') { closeDrawer(); go('customers'); openCustomer(iid); }
          else if (kind === 'todo') { closeDrawer(); go('todos'); openTodo(iid); }
          else if (kind === 'attachment') { closeDrawer(); go('inquiries'); if (parseInt(sub)) openInquiry(parseInt(sub)); }
          else if (kind === 'project') { closeDrawer(); go('knowledge'); S.project = iid; if (typeof selectProject === 'function') selectProject(iid); }
        });
      } catch (e) { close(); }
    }, 240);
  });
  document.addEventListener('click', e => { if (!e.target.closest('.global-search')) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
})();

/* ---------------- 文档中心：上传 / 归档 / 检索 ---------------- */
S.docQueue = [];
S.docOpts = null;

function docOptFills(opts) {
  const cats = opts.categories.map(x => `<option value="${esc(x.value)}">${esc(x.label)}</option>`).join('');
  const custs = '<option value="">不关联客户（仅归档）</option>' +
    opts.customers.map(x => `<option value="${x.id}">${esc(x.company_name)}</option>`).join('');
  const projs = '<option value="">不关联项目</option>' +
    opts.projects.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join('');
  $('docCategory').innerHTML = cats;
  $('docCustomer').innerHTML = custs;
  $('docProject').innerHTML = projs;
  $('docFilterCat').innerHTML = '<option value="">全部分类</option>' + cats;
  $('docFilterCustomer').innerHTML = '<option value="">全部客户</option>' + custs;
  $('docDropHint').textContent = '支持同时上传多个文件，单个 ≤ ' + opts.max_mb + ' MB';
}

async function ensureDocOpts() {
  if (S.docOpts) return S.docOpts;
  const o = await api('/api/documents/options');
  S.docOpts = o; docOptFills(o); return o;
}

function docQueryString() {
  return new URLSearchParams({ q: $('docQuery').value.trim(), category: $('docFilterCat').value,
    customer_id: $('docFilterCustomer').value, scope: $('docFilterScope').value }).toString();
}

async function loadDocuments() {
  loadTrashCount();          // 页签上的回收站计数随列表一起刷新
  try {
    await ensureDocOpts();
    const d = await api('/api/documents?' + docQueryString());
    $('docTotalNum').textContent = fmt(d.total_all);
    if ($('docTabCount')) $('docTabCount').textContent = ' ' + fmt(d.total_all);
    $('navDocs').textContent = d.total_all ? d.total_all : '';
    $('docListMeta').textContent = '共 ' + fmt(d.total_all) + ' 个文档 · ' + fsize(d.total_size) +
      '　当前筛选 ' + fmt(d.total) + ' 条';
    $('docCats').innerHTML = (d.by_category || []).map(x =>
      `<button class="doc-cat-chip" data-doccat="${esc(x.category)}">${esc(x.label)} <b>${x.n}</b></button>`).join('') ||
      '<span class="hint">还没有文档，拖入文件即可开始归档</span>';
    $('docCats').querySelectorAll('[data-doccat]').forEach(b => b.onclick = () => {
      $('docFilterCat').value = b.dataset.doccat; loadDocuments();
    });
    $('docTable').innerHTML = '<thead><tr><th>文件名</th><th>分类</th><th>大小</th><th>关联客户 / 项目</th><th>解析状态</th><th>上传时间</th><th>操作</th></tr></thead><tbody>' +
      d.items.map(r => `<tr>
        <td class="cell-main" title="${esc(r.file_name)}">${esc(cut(r.file_name, 42))}<div class="cell-sub">${esc(r.ext||'')}${r.note?' · '+esc(cut(r.note,30)):''}</div></td>
        <td><span class="tag neutral">${esc(r.category_label)}</span></td>
        <td class="nowrap">${fsize(r.size)}</td>
        <td>${r.customer_name ? esc(cut(r.customer_name,26)) : '<span class="hint">—</span>'}${r.project_name?'<div class="cell-sub">'+esc(cut(r.project_name,22))+'</div>':''}</td>
        <td><span class="tag ${r.parse_status==='parsed'?'success':r.parse_status==='need_ocr'?'warn':r.parse_status==='failed'?'danger':'neutral'}">${esc(r.parse_label)}</span></td>
        <td class="nowrap">${esc((r.uploaded_at||'').slice(0,16))}</td>
        <td class="nowrap">
          <a class="btn btn-sm" href="/api/documents/file?id=${r.id}&inline=1" target="_blank" rel="noopener" title="在新窗口打开原件">打开</a>
          <a class="btn btn-sm" href="/api/documents/file?id=${r.id}" download>下载</a>
          <button class="btn btn-sm" data-docedit="${r.id}">编辑</button>
          <button class="btn btn-sm" data-docdel="${r.id}">删除</button>
        </td></tr>`).join('') + '</tbody>';
    if (!d.items.length) $('docTable').innerHTML += '<tbody><tr><td colspan="7" class="empty">没有匹配的文档。点上方「上传文档」或直接把文件拖进虚线框</td></tr></tbody>';
    $('docTable').querySelectorAll('[data-docedit]').forEach(b => b.onclick = () => docEdit(b.dataset.docedit, d.items));
    $('docTable').querySelectorAll('[data-docdel]').forEach(b => b.onclick = async () => {
      const id = +b.dataset.docdel;
      try {
        const rr = await api('/api/documents/delete', {id: id});
        if (!rr.ok) return toast(rr.message, true);
        await loadDocuments();
        loadTrashCount();
        undoToast('已移入回收站', {kind: 'document', id: id}, async () => {
          await loadDocuments(); loadTrashCount();
        });
      } catch (e) { showError(e); }
    });
  } catch (e) { showError(e); }
}

function docEdit(id, items) {
  const r = items.find(x => String(x.id) === String(id)); if (!r) return;
  const opts = (S.docOpts && S.docOpts.categories) || [];
  const custs = (S.docOpts && S.docOpts.customers) || [];
  $('drawerTitle').textContent = '编辑归档信息';
  $('drawerBody').innerHTML = `
    <div class="hint" style="margin-bottom:10px">${esc(r.file_name)}</div>
    <label class="field"><span>文档分类</span><select class="select" id="edCat">${opts.map(x=>`<option value="${esc(x.value)}"${x.value===r.category?' selected':''}>${esc(x.label)}</option>`).join('')}</select></label>
    <label class="field"><span>关联客户</span><select class="select" id="edCust"><option value="">不关联</option>${custs.map(x=>`<option value="${x.id}"${x.id===r.customer_id?' selected':''}>${esc(x.company_name)}</option>`).join('')}</select></label>
    <label class="field"><span>备注</span><input class="input" id="edNote" value="${esc(r.note||'')}"></label>`;
  $('sheetOk').textContent = '保存';
  $('sheetOk').onclick = async () => {
    const body = { id: r.id, category: $('edCat').value,
      customer_id: +$('edCust').value || null, note: $('edNote').value.trim() };
    try { const rr = await api('/api/documents/update', body);
      toast(rr.message, !rr.ok); if (rr.ok) { closeDrawer(); await loadDocuments(); } } catch(e){ showError(e); }
  };
  openSheet();
}

function renderDocQueue() {
  $('docQueueCount').textContent = '文件 ' + S.docQueue.length;
  $('docQueue').innerHTML = S.docQueue.map((f, i) =>
    `<div class="dq-item"><span class="dq-name">${esc(cut(f.name, 48))}</span>
     <span class="hint">${fsize(f.size)}</span>
     <span class="dq-state" data-dqstate="${i}">待上传</span>
     <button class="icon-btn" data-dqrm="${i}" title="移除">✕</button></div>`).join('');
  $('docQueue').querySelectorAll('[data-dqrm]').forEach(b => b.onclick = () => {
    S.docQueue.splice(+b.dataset.dqrm, 1); renderDocQueue();
  });
}

function addDocFiles(files) {
  const o = S.docOpts || { max_mb: 20 };
  const lim = (o.max_mb || 20) * 1048576;
  let skipped = 0;
  for (const f of Array.from(files || [])) {
    if (f.size > lim) { skipped++; continue; }
    if (S.docQueue.some(x => x.name === f.name && x.size === f.size)) continue;
    S.docQueue.push(f);
  }
  renderDocQueue();
  if (skipped) toast(skipped + ' 个文件超过 ' + o.max_mb + ' MB 已跳过', true);
}

async function sendDocQueue() {
  if (!S.docQueue.length) return toast('请先选择或拖入文件', true);
  const btn = $('btnDocSend'); btn.disabled = true;
  const common = { category: $('docCategory').value,
    customer_id: +$('docCustomer').value || null,
    project_id: +$('docProject').value || null,
    inquiry_id: +S.docInquiryId || null,
    contract_id: +S.docContractId || null,
    note: $('docNote').value.trim(),
    batch_id: 'B' + Date.now() };
  let ok = 0, drafts = 0, treeNodes = 0, treeSkipped = '', treeKind = '';
  for (let i = 0; i < S.docQueue.length; i++) {
    const f = S.docQueue[i];
    const st = document.querySelector('[data-dqstate="' + i + '"]');
    if (st) st.textContent = '上传并解析中…';
    try {
      const b64 = await fileToBase64(f);
      const r = await api('/api/documents/upload', Object.assign({}, common,
        { file_name: f.name, data_base64: b64 }));
      if (r.ok) {
        ok++;
        if (r.outline && r.outline.count) drafts += r.outline.count;
        const tr = r.tree || {};
        if (tr.ok && tr.nodes) { treeNodes += tr.nodes; treeKind = tr.kind || treeKind; }
        else if (tr.message) treeSkipped = tr.message;
        if (st) {
          st.textContent = tr.ok && tr.nodes ? ('已归档 · 知识树 +' + tr.nodes) : '已归档';
          st.className = 'dq-state ok';
        }
      } else if (st) { st.textContent = r.message || '失败'; st.className = 'dq-state err'; }
    } catch (e) {
      if (st) { st.textContent = '失败'; st.className = 'dq-state err'; }
    }
  }
  btn.disabled = false;
  let msg = ok ? ('已归档 ' + ok + ' 个文档') : '上传失败，请检查文件类型';
  if (drafts) msg += '，解析出 ' + drafts + ' 个节点草案';
  if (treeNodes) msg += '；已生成 ' + treeNodes + ' 个知识树节点' + (treeKind ? '（' + treeKind + '）' : '');
  toast(msg, ok === 0);
  if (treeNodes && common.project_id) {
    undoToast('知识树已更新（' + treeNodes + ' 个节点）', null, () => {}, null, {
      label: '去查看', onClick: () => { go('knowledge'); selectProject(common.project_id);
        $('viewMode').value = 'mind'; renderTreeArea(); } });
  } else if (!treeNodes && treeSkipped) {
    console.info('未生成知识树：' + treeSkipped);
  }
  S.docQueue = []; S.docInquiryId = 0; S.docContractId = 0; renderDocQueue();
  await loadDocuments();
}

function openDocUpload(prefill) {
  closeDrawer();
  S.docInquiryId = 0;
  S.docContractId = (prefill && prefill.contract_id) || 0;
  S.docPane = 'doc';
  go('documents');
  setDocPane('doc', true);
  ensureDocOpts().then(() => {
    if (prefill) {
      if (prefill.customer_id) $('docCustomer').value = prefill.customer_id;
      if (prefill.project_id) $('docProject').value = prefill.project_id;
      if (prefill.inquiry_id) S.docInquiryId = prefill.inquiry_id;
      if (prefill.category) $('docCategory').value = prefill.category;
      if (prefill.note && !$('docNote').value) $('docNote').value = prefill.note;
    }
    const box = $('docDrop');
    if (box) box.scrollIntoView({ block: 'center', behavior: 'smooth' });
    $('docFileInput').click();
  }).catch(showError);
}

$('btnDocSearch').onclick = loadDocuments;
$('docQuery').addEventListener('keydown', e => { if (e.key === 'Enter') loadDocuments(); });
['docFilterCat','docFilterCustomer','docFilterScope'].forEach(id => $(id).onchange = loadDocuments);
$('btnDocClear').onclick = () => { S.docQueue = []; renderDocQueue(); };
$('btnDocSend').onclick = sendDocQueue;
$('docFileInput').onchange = e => { addDocFiles(e.target.files); e.target.value = ''; };
$('btnDocUpload').onclick = () => openDocUpload();
$('btnQuickUpload').onclick = () => openDocUpload();
$('topUpload').onclick = () => openDocUpload();
(function initDocDrop() {
  const box = $('docDrop'); if (!box) return;
  ['dragenter','dragover'].forEach(t => box.addEventListener(t, e => {
    e.preventDefault(); e.stopPropagation(); box.classList.add('drag-on'); }));
  ['dragleave','drop'].forEach(t => box.addEventListener(t, e => {
    e.preventDefault(); e.stopPropagation(); box.classList.remove('drag-on'); }));
  box.addEventListener('drop', e => addDocFiles(e.dataTransfer && e.dataTransfer.files));
  box.addEventListener('click', e => { if (e.target.tagName !== 'INPUT') $('docFileInput').click(); });
})();
document.addEventListener('click', e => {
  const b = e.target.closest('[data-upload-cust], [data-upload-inq], [data-upload-cat]');
  if (!b) return;
  const pre = {};
  if (b.dataset.uploadCust) pre.customer_id = b.dataset.uploadCust;
  if (b.dataset.uploadInq) pre.inquiry_id = b.dataset.uploadInq;
  if (b.dataset.uploadCat) pre.category = b.dataset.uploadCat;
  openDocUpload(pre);
});
async function refreshDocBadge() {
  try { const d = await api('/api/documents');
    $('navDocs').textContent = d.total_all ? d.total_all : ''; } catch(e){}
}

/* ---------------- 启动 ---------------- */
try { go('today'); } catch (e) { console.error(e); }
refreshStatus();
refreshTodoBadge();
setInterval(refreshStatus, 6000);
setInterval(refreshTodoBadge, 30000);
setInterval(() => { if (S.view === 'dashboard') loadDashboard(); else if (S.view === 'today') loadToday(true); }, 30000);
/* 概览页可见时才拉分布（地图脚本较重，不在别的页面加载） */
function maybeLoadGeo() {
  try {
    if ($('geoBox') && S.view === 'dashboard') loadGeo();
  } catch (e) { /* 概览之外的异常不影响主流程 */ }
}
setTimeout(maybeLoadGeo, 1200);
(function hookGeoOnView() {
  const orig = typeof go === 'function' ? go : null;
  if (!orig) return;
  window.go = go = function (view) {
    const r = orig.apply(this, arguments);
    if (view === 'dashboard') setTimeout(maybeLoadGeo, 200);
    return r;
  };
})();

/* ============================================================
   L 交互升级层（2026-11-15）：键盘可达 / 命令面板 / 加载反馈 / 空态引导
   全部为追加式监听，不改动任何既有函数、DOM、状态类与 API。
   依据：Linear 命令面板、web.dev 键盘可达性、NN/g 响应时限。
   ============================================================ */
(function uxEnhance() {
  const gs = $('globalSearch'), gr = $('globalResults');
  const body = document.body;

  /* ---- 1. 全局请求进度条：并发请求计数，仅用 body.is-fetching 一个状态类 ---- */
  let pending = 0, hideTimer = 0;
  const setFetching = (on) => {
    pending = Math.max(0, pending + (on ? 1 : -1));
    if (pending > 0) {
      clearTimeout(hideTimer);
      body.classList.add('is-fetching');
    } else {
      hideTimer = setTimeout(() => body.classList.remove('is-fetching'), 260);
    }
  };
  const nativeFetch = window.fetch;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    // 只对本地 API 显示进度条；导出下载由浏览器自行处理
    if (url.indexOf('/api/') === 0 && !(init && init.method === 'POST' &&
        /\/api\/docs\/upload|\/api\/documents\/upload/.test(url))) setFetching(true);
    return nativeFetch.apply(this, arguments).then(
      r => { setFetching(false); return r; },
      e => { setFetching(false); throw e; });
  };

  /* ---- 2. 命令面板：Ctrl/Cmd+K 聚焦，↑↓ 选择，Enter 打开，Esc 关闭 ---- */
  let activeIdx = -1;
  const items = () => Array.from(gr ? gr.querySelectorAll('.gs-item') : []);
  const setActive = (n) => {
    const list = items();
    if (!list.length) { activeIdx = -1; return; }
    activeIdx = (n + list.length) % list.length;
    list.forEach((b, i) => b.classList.toggle('is-active', i === activeIdx));
    const el = list[activeIdx];
    if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
  };
  document.addEventListener('keydown', (e) => {
    const k = (e.key || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && k === 'k') {
      e.preventDefault();
      if (gs) { gs.focus(); gs.select(); }
      return;
    }
    if (!gs || document.activeElement !== gs) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive(activeIdx + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(activeIdx - 1); }
    else if (e.key === 'Enter') {
      const list = items();
      if (list.length) {
        e.preventDefault();
        (list[activeIdx >= 0 ? activeIdx : 0]).click();
        activeIdx = -1;
      }
    } else if (e.key === 'Escape') {
      gs.blur(); activeIdx = -1;
      if (gr) gr.classList.remove('show');
    }
  });
  // 结果重绘后重置键盘高亮（MutationObserver 不改动原渲染逻辑）
  if (gr && window.MutationObserver) {
    new MutationObserver(() => { activeIdx = -1; }).observe(gr, { childList: true });
  }

  /* ---- 3. 按钮忙态：点击后加 is-busy，请求结束/超时自动解除 ---- */
  const BUSY = ['topSync', 'sideSync', 'btnDigestRun', 'btnDailyRun',
                'btnDedupeScan', 'btnClassify', 'btnRebuild', 'mdRebuild',
                'btnPipelineRefresh', 'btnDocSend', 'btnASearch', 'btnSearch'];
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button.btn');
    if (!b || !b.id || BUSY.indexOf(b.id) < 0 || b.disabled) return;
    b.classList.add('is-busy');
    setTimeout(() => b.classList.remove('is-busy'), 2200);
  }, true);

  /* ---- 4. 空状态引导：给纯文字空态补一句可操作提示（不改原文案与 DOM 结构） ---- */
  const EMPTY_HINT = {
    docTable: '点上方「⬆ 上传文档」或把文件拖进虚线框，即可开始归档。',
    custTable: '试试放宽筛选条件，或新建一条客户档案。',
    inqTable: '切换「全部邮件」或调整筛选条件，也可先同步邮箱。',
    attTable: '同步邮箱后，邮件附件会自动出现在这里。',
    todoTable: '调整筛选条件，或点「立即整理今日邮件」生成待办。',
    treeArea: '上传项目文本或点「+ 节点」开始搭建知识树。'
  };
  const decorateEmpty = () => {
    Object.keys(EMPTY_HINT).forEach(id => {
      const box = $(id);
      if (!box) return;
      const cells = box.querySelectorAll('td.empty, div.empty');
      cells.forEach(el => {
        if (el.querySelector('.empty-hint')) return;
        const p = document.createElement('div');
        p.className = 'empty-hint';
        p.textContent = EMPTY_HINT[id];
        el.appendChild(p);
      });
    });
    document.querySelectorAll('.md-empty, .gs-empty').forEach(el => {
      if (el.querySelector('.empty-hint')) return;
      const p = document.createElement('div');
      p.className = 'empty-hint';
      p.textContent = '没有匹配结果，换个关键词或放宽筛选条件试试。';
      el.appendChild(p);
    });
  };
  // 视图切换与定时轻量补装饰；重复执行有幂等保护
  const nav = $('nav');
  if (nav) nav.addEventListener('click', () => setTimeout(decorateEmpty, 420));
  setInterval(decorateEmpty, 4000);
  setTimeout(decorateEmpty, 900);
})();

/* ============================================================
   M 收付款进度（参考用户 OGC 二线付款表：KPI + 堆叠进度条 +
     分批结算 + 收款流水 + 计算方法）
   ============================================================ */
S.payId = 0;
S.pay = null;
S.payCollapsed = {};      // 项目分组折叠状态（按 key 记忆）
S.payProjects = [];       // 后端按项目聚合的结果
S.payProjectOpts = [];    // 归项目下拉的选项

const money = (v, cur) => {
  if (v === null || v === undefined) return '—';
  const sym = cur === 'CNY' ? '¥' : cur === 'EUR' ? '€' : '$';
  const n = Math.abs(Number(v)).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (v < 0 ? '-' : '') + sym + n;
};
const money0 = (v, cur) => {
  if (v === null || v === undefined) return '—';
  const sym = cur === 'CNY' ? '¥' : cur === 'EUR' ? '€' : '$';
  return (v < 0 ? '-' : '') + sym + Math.abs(Number(v)).toLocaleString('en-US', { maximumFractionDigits: 0 });
};
const pct1 = v => (v == null ? '—' : (Number(v) * 100).toFixed(1) + '%');
const diffTag = (v, cur) => {
  if (v === null || v === undefined) return '<span class="hint">—</span>';
  if (Math.abs(v) < 0.005) return '<span class="tag success">已平</span>';
  return `<span class="tag ${v > 0 ? 'warn' : 'danger'}">${money(v, cur)}</span>`;
};

/* ---------------- 收付款：项目维度概览 ----------------
   每个项目一行（当前数据模型里 1 份合同 = 1 个项目），
   横向可比"合同额 / 已收 / 未收 / 进度 / 下一到期"，点行切换下方明细。
   分组口径说明：合同表暂无 project_id，故按合同自身作为项目单元；
   将来把多份合同挂到同一 project_id 时，只需在此按 project 聚合。 */
S.payItems = [];

function payProjFilters() {
  return {
    q: ($('payProjQuery').value || '').trim().toLowerCase(),
    onlyOpen: $('payProjOnlyOpen').checked,
    sort: $('payProjSort').value
  };
}

function payGroupOf(items) {
  const meta = {};
  (S.payProjects || []).forEach(g => { meta[g.key] = g; });
  const order = [], idx = {};
  (items || []).forEach(it => {
    const key = it.project_id ? 'p' + it.project_id : 'c' + it.id;
    if (!idx[key]) {
      idx[key] = { key: key, project_id: it.project_id || null,
        name: it.project_name || it.title || ('合同#' + it.id),
        unassigned: !it.project_id, agg: meta[key] || null, contracts: [] };
      order.push(idx[key]);
    }
    idx[key].contracts.push(it);
  });
  return order;
}

function payAgg(list) {
  const by = {};
  list.forEach(x => {
    const c = x.currency || 'USD';
    by[c] = by[c] || { total: 0, received: 0, outstanding: 0 };
    by[c].total += +x.contract_total || 0;
    by[c].received += +x.received_total || 0;
    by[c].outstanding += +x.outstanding || 0;
  });
  const curs = Object.keys(by);
  if (curs.length !== 1) return { multi: true, curs: curs };
  const a = by[curs[0]];
  return { multi: false, cur: curs[0], total: a.total, received: a.received,
    outstanding: a.outstanding, pct: a.total ? a.received / a.total : 0 };
}

function renderPayProjects(items) {
  const f = payProjFilters();
  let list = (items || []).filter(x => {
    if (f.onlyOpen && !(x.outstanding > 0.005)) return false;
    if (!f.q) return true;
    return [x.title, x.contract_no, x.po_no, x.customer_name, x.project_name]
      .filter(Boolean).join(' ').toLowerCase().indexOf(f.q) >= 0;
  });
  list.sort((a, b) => f.sort === 'total' ? (b.contract_total - a.contract_total)
    : f.sort === 'updated' ? String(b.updated_at || '').localeCompare(String(a.updated_at || ''))
    : (b.outstanding - a.outstanding));

  const groups = payGroupOf(list);
  const all = payAgg(list);
  const fmt = v => all.multi ? '多币种' : money0(v, all.cur);
  $('payProjMeta').textContent = groups.length + ' 个项目 · ' + list.length + ' 份合同' +
    (list.length !== (items || []).length ? '（已筛选）' : '');
  $('payProjSum').innerHTML = [
    ['项目数', groups.length + ' 个'],
    ['合同额合计', fmt(all.total)],
    ['已收合计', fmt(all.received)],
    ['未收合计', fmt(all.outstanding)]
  ].map(x => '<div class="ps-item"><span>' + x[0] + '</span><b>' + x[1] + '</b></div>').join('');

  const opts = (S.payProjectOpts || []).map(o =>
    '<option value="' + o.id + '">' + esc(cut(o.name, 24)) + '</option>').join('');
  const rows = [];
  groups.forEach(g => {
    const ga = payAgg(g.contracts);
    const gfmt = v => ga.multi ? '多币种' : money0(v, ga.cur);
    const open = !S.payCollapsed[g.key];
    rows.push('<tr class="pay-group" data-paygroup="' + g.key + '"><td colspan="10">' +
      '<div class="pay-group-in">' +
      '<button class="pay-caret" data-caret="' + g.key + '" aria-expanded="' + (open ? 'true' : 'false') +
        '" aria-label="' + (open ? '收起' : '展开') + '">' + (open ? '▾' : '▸') + '</button>' +
      '<b class="pg-name">' + esc(cut(g.name, 40)) + '</b>' +
      '<span class="tag ' + (g.unassigned ? 'warn' : 'neutral') + '">' +
        (g.unassigned ? '未归项目' : g.contracts.length + ' 份合同') + '</span>' +
      '<span class="pg-m">合同额 ' + gfmt(ga.total) + '</span>' +
      '<span class="pg-m">已收 ' + gfmt(ga.received) + '</span>' +
      '<span class="pg-m' + (ga.outstanding > 0.005 ? ' out' : '') + '">未收 ' + gfmt(ga.outstanding) + '</span>' +
      '<span class="pg-m">' + (ga.multi ? '—' : pct1(Math.max(0, Math.min(1, ga.pct)))) + '</span></div></td></tr>');
    if (!open) return;
    g.contracts.forEach(x => {
      const pct = Math.max(0, Math.min(1, x.received_pct || 0));
      const nd = x.next_due;
      rows.push('<tr data-payproj="' + x.id + '"' + (x.id === S.payId ? ' class="on"' : '') + '>' +
        '<td class="pay-sub"><div class="cell-main">' + esc(cut(x.title || ('合同#' + x.id), 40)) + '</div>' +
        '<div class="cell-sub">' + esc(x.contract_no || '') +
        (x.po_no ? ' · PO ' + esc(x.po_no) : '') + '</div></td>' +
        '<td>' + esc(cut(x.customer_name || '—', 18)) + '</td>' +
        '<td>' + esc(x.currency || 'USD') + '</td>' +
        '<td class="num">' + money0(x.contract_total, x.currency) + '</td>' +
        '<td class="num">' + money0(x.received_total, x.currency) + '</td>' +
        '<td class="num' + (x.outstanding > 0.005 ? ' pay-out' : '') + '">' +
          money0(x.outstanding, x.currency) + '</td>' +
        '<td class="num"><span class="pay-mini"><i style="width:' + (pct * 100).toFixed(1) + '%"></i></span>' +
          pct1(pct) + '</td>' +
        '<td class="t">' + (nd ? esc(nd.date || '待定') : '—') + '</td>' +
        '<td class="num">' + (x.batches || 0) + '</td>' +
        '<td class="t pay-row-act">' +
          '<select class="pay-assign" data-assign="' + x.id + '" title="归到哪个项目" aria-label="所属项目">' +
            '<option value="">未归项目</option>' + opts + '</select>' +
          '<button class="btn btn-sm" data-payopen="' + x.id + '">打开</button></td></tr>');
    });
  });

  $('payProjTable').innerHTML = '<thead><tr>' +
    ['项目 / 合同', '客户', '币种', '合同额', '已收', '未收', '收款进度', '下一到期', '批次', '']
      .map((h, i) => '<th' + (i > 2 && i < 7 ? ' class="num"' : '') + '>' + h + '</th>').join('') +
    '</tr></thead><tbody>' + (rows.join('') ||
      '<tr><td colspan="10" class="empty">没有匹配的项目</td></tr>') + '</tbody>';

  const tbl = $('payProjTable');
  tbl.querySelectorAll('[data-caret]').forEach(b => {
    b.onclick = e => {
      e.stopPropagation();
      const k = b.dataset.caret;
      S.payCollapsed[k] = !S.payCollapsed[k];
      renderPayProjects(S.payItems);
    };
  });
  tbl.querySelectorAll('[data-payproj]').forEach(tr => {
    tr.onclick = e => {
      if (e.target.closest('[data-payopen],[data-assign]')) return;
      selectPayProject(+tr.dataset.payproj);
    };
  });
  tbl.querySelectorAll('[data-payopen]').forEach(b => {
    b.onclick = e => { e.stopPropagation(); selectPayProject(+b.dataset.payopen); };
  });
  tbl.querySelectorAll('[data-assign]').forEach(sel => {
    const it = list.find(x => String(x.id) === sel.dataset.assign);
    if (it && it.project_id) sel.value = String(it.project_id);
    sel.onclick = e => e.stopPropagation();
    sel.onchange = e => {
      e.stopPropagation();
      assignPayProject(+sel.dataset.assign, sel.value);
    };
  });
}

async function assignPayProject(id, pid) {
  try {
    const r = await api('/api/payments/contract', { id: id, project_id: pid ? +pid : 0 });
    toast(r.ok ? '已归入项目' : (r.message || '保存失败'), !r.ok);
    if (r.ok) await loadPayments();
  } catch (e) { showError(e); }
}

function selectPayProject(id) {
  S.payId = id;
  const it = (S.payItems || []).filter(x => x.id === id)[0];
  noteDetail('payproj', id, it && (it.title || it.contract_no));
  $('payCurrent').textContent = it ? cut(it.title || it.contract_no || ('项目#' + id), 24) : '未选择项目';
  $('payProjTable').querySelectorAll('[data-payproj]').forEach(tr => {
    tr.classList.toggle('on', +tr.dataset.payproj === id);
  });
  loadPaymentDetail(id);
}

async function loadPayments() {
  loadAiStatus(); loadAiHistory();
  try {
    const d = await api('/api/payments');
    S.payItems = d.items || [];
    S.payProjects = d.projects || [];
    S.payProjectOpts = d.project_options || [];
    if (!S.payItems.length) {
      $('payProjTable').innerHTML = '<tbody><tr><td class="empty">还没有付款合同。点下方按钮导入 OGC 示例数据。</td></tr></tbody>';
      $('payProjSum').innerHTML = ''; $('payProjMeta').textContent = '';
      $('payCurrent').textContent = '未选择项目';
      $('payKpis').innerHTML = '';
      $('payBar').innerHTML = '';
      $('payLegend').innerHTML = '';
      $('payReceiptTable').innerHTML = '';
      $('payMethodList').innerHTML = '';
      $('payTitle').textContent = '项目收付款';
      $('payMeta').textContent = '按项目归集 · 分批结算 · 预付款抵扣 · 到期提醒';
      if (!S.payEmptyShown) {
        S.payEmptyShown = 1;
        const box = $('payProjTable').querySelector('td.empty');
        if (box) {
          const b = document.createElement('button');
          b.className = 'btn btn-primary btn-sm';
          b.textContent = '导入 OGC 二线付款数据';
          b.onclick = async () => {
            try { const r = await api('/api/payments/seed', {});
              toast(r.message, !r.ok); if (r.ok) { S.payEmptyShown = 0; loadPayments(); } } catch (e) { showError(e); }
          };
          box.appendChild(document.createElement('br'));
          box.appendChild(b);
        }
      }
      return;
    }
    S.payEmptyShown = 0;
    if (!S.payId || !S.payItems.some(x => x.id === S.payId)) S.payId = S.payItems[0].id;
    renderPayProjects(S.payItems);
    selectPayProject(S.payId);
  } catch (e) { showError(e); }
}

async function loadPaymentDetail(cid) {
  try {
    const d = await api('/api/payments/' + cid);
    if (!d.ok) { toast(d.message || '加载失败', true); return; }
    S.payId = cid; S.pay = d;
    const c = d.contract, s = d.summary, cur = s.currency;
    $('payTitle').textContent = c.title || '合同收付款';
    $('payMeta').textContent = [c.contract_no && ('合同 ' + c.contract_no),
      c.po_no && ('PO ' + c.po_no), c.customer_name, cur].filter(Boolean).join(' · ');

    const nd = s.next_due;
    $('payKpis').innerHTML = [
      ['合同总额', money0(s.contract_total, cur), `原合同 ${money0(s.original_value, cur)} + 补充 ${money0(s.supplemental_value, cur)} + 运费差额 ${money0(s.freight_total, cur)}`, ''],
      ['已收', money0(s.received_total, cur), `占 ${pct1(s.received_pct)}`, 'ok'],
      ['未收', money0(s.outstanding, cur), `${s.batches} 个批次 · 已发 ${s.containers}/${s.est_containers || '—'} 柜`, 'warn'],
      ['下一到期', nd ? (nd.date || '待定') : '无', nd ? `第 ${nd.batch} 批 ${nd.kind === 'retention' ? '尾款' : '提单款'} ${money0(nd.amount, cur)}` : '暂无待收节点', nd ? 'warn' : '']
    ].map(([k, v, hint, cls]) =>
      `<div class="pay-kpi ${cls}"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${esc(hint)}</div></div>`).join('');

    const segs = s.segments || [];
    const total = segs.reduce((a, b) => a + b.amount, 0) || 1;
    $('payBar').innerHTML = segs.map(x =>
      `<i class="seg-${x.key.replace(/[^a-zA-Z]/g, '')}" style="width:${Math.max(0.4, x.amount / total * 100)}%" title="${esc(x.label)} ${money(x.amount, cur)}"></i>`).join('');
    $('payLegend').innerHTML = segs.map(x =>
      `<span><i class="seg-${x.key.replace(/[^a-zA-Z]/g, '')}"></i>${esc(x.label)} <b>${money(x.amount, cur)}</b> <em>${pct1(x.amount / total)}</em></span>`).join('');
    $('payProgressHint').textContent = `已收 ${pct1(s.received_pct)}，未收 ${money0(s.outstanding, cur)}；预付款余额 ${money0(s.advance_balance, cur)}`;

    const rows = d.batches || [];
    $('payBatchTable').innerHTML = '<thead><tr>' +
      ['批次', 'PI 号', '提单号', '提单日期', '柜数', '货值', '运费差额', '本批发票额',
        '预付款抵扣', '提单应付', '已收', '差额', '尾款', '尾款到期', '尾款已收', '操作']
        .map((h, i) => `<th${i < 4 ? ' class="t"' : ''}>${h}</th>`).join('') + '</tr></thead><tbody>' +
      rows.map(b => `<tr>
        <td class="t"><b>${b.batch_no}</b>${b.deduct_advance === 'Y' ? ' <span class="tag warn">扣预付</span>' : ''}</td>
        <td class="t">${esc(b.pi_no || '—')}</td>
        <td class="t">${esc(b.bl_no || '—')}</td>
        <td class="t">${esc(b.bl_date || '—')}</td>
        <td>${b.containers || 0}</td>
        <td>${money(b.goods_value, cur)}</td>
        <td>${money(b.freight_adj, cur)}</td>
        <td><b>${money(b.invoice_total, cur)}</b></td>
        <td>${money(b.advance_offset, cur)}</td>
        <td>${money(b.due_bl, cur)}</td>
        <td>${money(b.bl_received, cur)}</td>
        <td>${diffTag(b.bl_diff, cur)}</td>
        <td>${money(b.retention, cur)}</td>
        <td class="t">${esc(b.retention_due || '—')}</td>
        <td>${money(b.retention_received, cur)}</td>
        <td class="nowrap">
          <button class="btn btn-sm" data-paybatch="${b.id}">编辑</button>
          <button class="btn btn-sm" data-paydel="batch:${b.id}">删除</button>
        </td></tr>`).join('') + '</tbody>';
    $('payBatchTable').querySelectorAll('[data-paybatch]').forEach(b =>
      b.onclick = () => openPayBatch(rows.find(x => String(x.id) === b.dataset.paybatch)));
    $('payBatchTable').querySelectorAll('[data-paydel]').forEach(b => b.onclick = async () => {
      const [kind, id] = b.dataset.paydel.split(':');
      try {
        const r = await api('/api/payments/delete', { kind, id: +id });
        if (!r.ok) return toast(r.message, true);
        await loadPaymentDetail(S.payId);
        loadTrashCount();
        undoToast('批次已移入回收站', {kind: kind, id: +id}, async () => {
          await loadPaymentDetail(S.payId); loadTrashCount();
        });
      } catch (e) { showError(e); }
    });

    const rs = d.receipts || [];
    $('payReceiptMeta').textContent = `共 ${rs.length} 笔，合计 ${money(s.received_total, cur)}`;
    $('payReceiptTable').innerHTML = '<thead><tr><th class="t">日期</th><th class="t">类型</th><th>批次</th><th class="t">银行流水号</th><th>金额</th><th>操作</th></tr></thead><tbody>' +
      rs.map(r => `<tr data-rcpt="${r.id}" data-amt="${r.amount}" data-date="${esc(r.date || '')}" data-ref="${esc(r.bank_ref || '')}">
        <td class="t">${esc(r.date || '—')}</td>
        <td class="t"><span class="tag neutral">${esc(r.type)}</span>${r.source === 'ai' ? `<span class="tag neutral" title="AI 识别导入${r.confidence ? ' · 置信度 ' + Math.round(r.confidence * 100) + '%' : ''}">AI</span>` : ''}</td>
        <td>${r.batch_no == null ? '—' : r.batch_no}</td>
        <td class="t">${esc(r.bank_ref || '—')}</td>
        <td><b>${money(r.amount, cur)}</b></td>
        <td class="nowrap"><button class="btn btn-sm" data-paydel="receipt:${r.id}">删除</button></td>
      </tr>`).join('') + '</tbody>';
    $('payReceiptTable').querySelectorAll('[data-paydel]').forEach(b => b.onclick = async () => {
      const [kind, id] = b.dataset.paydel.split(':');
      try {
        const r = await api('/api/payments/delete', { kind, id: +id });
        if (!r.ok) return toast(r.message, true);
        await loadPaymentDetail(S.payId);
        loadTrashCount();
        undoToast('收款记录已移入回收站', {kind: kind, id: +id}, async () => {
          await loadPaymentDetail(S.payId); loadTrashCount();
        });
      } catch (e) { showError(e); }
    });

    $('payMethodList').innerHTML = [
      `本批货值 = Σ（本批发货数量 × 合同单价），逐行四舍五入到分。`,
      `海运费差额 = 柜数 ×（实际海运费/柜 − 单价内含 ${money0(c.base_freight_per_unit, cur)}）。`,
      `本批发票额 = 货值 + 海运费差额；见提单付 ${pct1(c.bl_pct)}。`,
      `尾款 ${pct1(c.retention_pct)} 按本批发票额，提单日后 ${c.retention_days} 天内支付。`,
      c.advance_offset_mode === 'pro_rata'
        ? `预付款抵扣：按每批货值 ${pct1(c.advance_pct)} 逐批抵扣。`
        : `预付款 ${pct1(c.advance_pct)} 不逐批扣：确认最终合同额后，从最后一批（或几批）扣除，扣满实收预付款为止。`
    ].map(x => `<li>${esc(x)}</li>`).join('');
    $('payWatch').textContent = c.remark || '';
  } catch (e) { showError(e); }
}

function openPayBatch(b) {
  const cur = S.pay && S.pay.summary ? S.pay.summary.currency : 'USD';
  const isNew = !b;
  b = b || { batch_no: (S.pay ? (S.pay.batches || []).length + 1 : 1), items: [] };
  const items = (b.items || []).map(i => ({ ...i }));
  $('drawerTitle').textContent = isNew ? '新增批次' : `编辑第 ${b.batch_no} 批`;
  $('drawerBody').innerHTML = `
    <div class="form-row">
      <label class="field"><span>批次号</span><input class="input" id="pbNo" type="number" value="${b.batch_no || 1}"></label>
      <label class="field"><span>柜数（40HQ）</span><input class="input" id="pbCtn" type="number" value="${b.containers || 0}"></label>
      <label class="field"><span>实际运费/柜（${esc(cur)}）</span><input class="input" id="pbFreight" type="number" step="0.01" value="${b.freight_per_40hq ?? ''}" placeholder="未到货可留空"></label>
    </div>
    <div class="form-row">
      <label class="field"><span>PI 号</span><input class="input" id="pbPi" value="${esc(b.pi_no || '')}"></label>
      <label class="field"><span>发票号</span><input class="input" id="pbInv" value="${esc(b.invoice_no || '')}"></label>
    </div>
    <div class="form-row">
      <label class="field"><span>提单号</span><input class="input" id="pbBl" value="${esc(b.bl_no || '')}"></label>
      <label class="field"><span>提单日期</span><input class="input" id="pbDate" type="date" value="${esc(b.bl_date || '')}"></label>
      <label class="field"><span>船名航次</span><input class="input" id="pbVessel" value="${esc(b.vessel_voyage || '')}"></label>
    </div>
    <label class="field"><span>本批扣预付款</span><label class="switch"><input type="checkbox" id="pbDeduct" ${b.deduct_advance === 'Y' ? 'checked' : ''}><i></i></label></label>
    <div class="sec-title">货物明细（留空则用「直接货值」）</div>
    <div id="pbItems" class="pb-items"></div>
    <div class="filters" style="margin-top:8px">
      <button class="btn btn-sm" id="pbAddItem">+ 明细行</button>
      <label class="field" style="max-width:200px"><span>直接货值（可选）</span><input class="input" id="pbGoods" type="number" step="0.01" value="${b.goods_value_override ?? ''}"></label>
    </div>`;
  const renderItems = () => {
    $('pbItems').innerHTML = items.map((it, i) => `<div class="pb-item">
      <input class="input" data-pi-name="${i}" placeholder="品名" value="${esc(it.item || '')}">
      <input class="input" data-pi-qty="${i}" type="number" step="0.01" placeholder="数量" value="${it.qty ?? ''}">
      <input class="input" data-pi-unit="${i}" placeholder="单位" value="${esc(it.unit || 'm2')}">
      <input class="input" data-pi-price="${i}" type="number" step="0.01" placeholder="单价" value="${it.unit_price ?? ''}">
      <button class="icon-btn" data-pi-rm="${i}" title="移除">✕</button></div>`).join('') ||
      '<div class="hint">暂无明细行</div>';
    $('pbItems').querySelectorAll('[data-pi-rm]').forEach(x => x.onclick = () => {
      collect(); items.splice(+x.dataset.piRm, 1); renderItems();
    });
  };
  const collect = () => {
    $('pbItems').querySelectorAll('[data-pi-name]').forEach(el => {
      const i = +el.dataset.piName;
      items[i] = items[i] || {};
      items[i].item = el.value.trim();
      items[i].qty = +($(`[data-pi-qty="${i}"]`) || {}).value || 0;
      items[i].unit = ($(`[data-pi-unit="${i}"]`) || {}).value || '';
      items[i].unit_price = +($(`[data-pi-price="${i}"]`) || {}).value || 0;
    });
  };
  renderItems();
  $('pbAddItem').onclick = () => { collect(); items.push({ item: '', qty: 0, unit: 'm2', unit_price: 0 }); renderItems(); };
  $('sheetOk').textContent = '保存批次';
  $('sheetOk').onclick = async () => {
    collect();
    const body = {
      id: b.id || null, contract_id: S.payId,
      batch_no: +$('pbNo').value || 1, containers: +$('pbCtn').value || 0,
      freight_per_40hq: $('pbFreight').value === '' ? null : +$('pbFreight').value,
      pi_no: $('pbPi').value.trim(), invoice_no: $('pbInv').value.trim(),
      bl_no: $('pbBl').value.trim(), bl_date: $('pbDate').value,
      vessel_voyage: $('pbVessel').value.trim(),
      deduct_advance: $('pbDeduct').checked ? 'Y' : 'N',
      goods_value_override: $('pbGoods').value === '' ? null : +$('pbGoods').value,
      items: items.filter(x => (x.item || '').trim())
    };
    try { const r = await api('/api/payments/batch', body);
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); loadPaymentDetail(S.payId); } } catch (e) { showError(e); }
  };
  openSheet();
}

function openPayReceipt() {
  const cur = S.pay && S.pay.summary ? S.pay.summary.currency : 'USD';
  const types = ['Advance', 'Supplemental', 'B/L payment', 'Retention', 'Other'];
  const batches = (S.pay && S.pay.batches) || [];
  $('drawerTitle').textContent = '新增收款' + (cur ? '（' + cur + '）' : '');
  $('drawerBody').innerHTML = `
    <div class="form-row">
      <label class="field"><span>日期</span><input class="input" id="prDate" type="date" value="${new Date().toISOString().slice(0, 10)}"></label>
      <label class="field"><span>类型</span><select class="select" id="prType">${types.map(t => `<option value="${t}">${esc(t)}</option>`).join('')}</select></label>
      <label class="field"><span>批次（预付款/补充协议可不选）</span><select class="select" id="prBatch"><option value="">—</option>${batches.map(b => `<option value="${b.batch_no}">第 ${b.batch_no} 批</option>`).join('')}</select></label>
    </div>
    <div class="form-row">
      <label class="field"><span>金额</span><input class="input" id="prAmount" type="number" step="0.01" placeholder="0.00"></label>
      <label class="field"><span>银行流水号</span><input class="input" id="prRef" placeholder="FT..."></label>
    </div>
    <label class="field"><span>备注</span><input class="input" id="prNote"></label>`;
  $('sheetOk').textContent = '保存收款';
  $('sheetOk').onclick = async () => {
    const amt = +$('prAmount').value;
    if (!amt) return toast('请填写金额', true);
    const body = { contract_id: S.payId, date: $('prDate').value, type: $('prType').value,
      batch_no: $('prBatch').value === '' ? null : +$('prBatch').value,
      amount: amt, bank_ref: $('prRef').value.trim(), remark: $('prNote').value.trim() };
    try { const r = await api('/api/payments/receipt', body);
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); loadPaymentDetail(S.payId); } } catch (e) { showError(e); }
  };
  openSheet();
}

/* 项目概览的筛选与排序：只在本地重排，不重新请求 */
let payProjTimer = null;
$('payProjQuery').addEventListener('input', () => {
  clearTimeout(payProjTimer);
  payProjTimer = setTimeout(() => renderPayProjects(S.payItems), 220);
});
$('payProjOnlyOpen').onchange = () => renderPayProjects(S.payItems);
$('payProjSort').onchange = () => renderPayProjects(S.payItems);
$('btnPayAddBatch').onclick = () => { if (!S.payId) return toast('请先创建或导入合同', true); openPayBatch(null); };
$('btnPayAddReceipt').onclick = () => { if (!S.payId) return toast('请先创建或导入合同', true); openPayReceipt(); };
$('btnPayExport').onclick = () => {
  if (!S.pay) return toast('暂无可导出的数据', true);
  const c = S.pay.contract, s = S.pay.summary, cur = s.currency;
  const lines = [['合同', c.contract_no], ['PO', c.po_no], ['币种', cur], [],
    ['汇总', '金额'],
    ['合同总额', s.contract_total], ['已收', s.received_total], ['未收', s.outstanding],
    ['预付款余额', s.advance_balance], [], ['批次', 'PI号', '提单号', '提单日期', '柜数',
      '货值', '运费差额', '发票额', '预付款抵扣', '提单应付', '已收', '差额', '尾款', '尾款到期', '尾款已收']];
  (S.pay.batches || []).forEach(b => lines.push([b.batch_no, b.pi_no, b.bl_no, b.bl_date,
    b.containers, b.goods_value, b.freight_adj, b.invoice_total, b.advance_offset,
    b.due_bl, b.bl_received, b.bl_diff, b.retention, b.retention_due, b.retention_received]));
  lines.push([], ['收款日期', '类型', '批次', '银行流水号', '金额']);
  (S.pay.receipts || []).forEach(r => lines.push([r.date, r.type, r.batch_no, r.bank_ref, r.amount]));
  const csv = '\ufeff' + lines.map(row => row.map(v =>
    v === null || v === undefined ? '' : `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  a.download = `收付款_${c.contract_no || S.payId}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
};

/* ============================================================
   N 数据备份与恢复
   ============================================================ */
async function loadBackup() {
  try {
    const d = await api('/api/backup/status');
    const cfg = d.config || {};
    $('bkEnabled').checked = !!cfg.enabled;
    $('bkInterval').value = cfg.interval_hours;
    $('bkFullDays').value = cfg.full_every_days;
    $('bkKeep').value = cfg.keep;
    $('bkKeepFull').value = cfg.keep_full;
    $('bkDest').value = cfg.dest_dir || '';
    $('bkMirror').value = cfg.mirror_dir || '';
    $('bkEncrypt').checked = !!cfg.encrypt;
    $('bkSecrets').checked = !!cfg.include_secrets;
    const overdue = d.overdue;
    $('bkState').innerHTML = d.last_at
      ? `<span class="tag ${overdue ? 'warn' : 'success'}">最近备份 ${esc(d.last_at)}</span>`
      : '<span class="tag warn">尚未备份</span>';
    $('bkSummary').innerHTML = [
      ['备份文件', d.total + ' 份（轻量 ' + d.db_count + ' / 完整 ' + d.full_count + '）'],
      ['占用空间', fsize(d.total_size)],
      ['最近一次', d.last_at || '—', d.last_mode === 'full' ? '完整' : d.last_mode === 'db' ? '数据库' : ''],
      ['上次校验', d.last_ok ? '通过' : '未通过 / 未记录'],
      ['副本目录', d.mirror_dir || '未设置'],
      ['加密', cfg.encrypt ? '已启用（仅本机可解密）' : '未启用']
    ].map(([k, v, extra]) =>
      `<div class="bk-item"><span>${k}</span><b>${esc(v)}</b>${extra ? `<em>${esc(extra)}</em>` : ''}</div>`).join('');
    $('bkTable').innerHTML = '<thead><tr><th class="t">备份文件</th><th class="t">类型</th><th>大小</th><th class="t">时间</th><th class="t">状态</th><th>操作</th></tr></thead><tbody>' +
      (d.items.length ? d.items.map(x => `<tr>
        <td class="t cell-main">${esc(cut(x.file, 44))}</td>
        <td class="t"><span class="tag neutral">${x.mode === 'full' ? '完整' : '数据库'}</span>${x.encrypted ? ' <span class="tag success">加密</span>' : ''}</td>
        <td>${fsize(x.size)}</td>
        <td class="t">${esc(x.mtime)}</td>
        <td class="t">${x.sha256 ? '<span class="hint" title="' + esc(x.sha256) + '">' + esc(x.sha256.slice(0, 10)) + '…</span>' : '<span class="hint">—</span>'}</td>
        <td class="nowrap">
          <button class="btn btn-sm" data-bkv="${esc(x.file)}">校验</button>
          <button class="btn btn-sm" data-bkr="${esc(x.file)}">恢复</button>
          <button class="btn btn-sm" data-bkd="${esc(x.file)}">删除</button>
        </td></tr>`).join('')
        : '<tr><td colspan="6" class="empty">还没有备份。建议立即做一次完整备份。</td></tr>') + '</tbody>';
    $('bkTable').querySelectorAll('[data-bkv]').forEach(b => b.onclick = async () => {
      b.classList.add('is-busy');
      try { const r = await api('/api/backup/verify', { file: b.dataset.bkv });
        toast(r.ok ? r.message : ('校验失败：' + r.message), !r.ok); } catch (e) { showError(e); }
      finally { b.classList.remove('is-busy'); }
    });
    $('bkTable').querySelectorAll('[data-bkr]').forEach(b => b.onclick = async () => {
      if (!(await tdConfirm('将把该备份解压到 data\\restore-时间戳 目录（不会覆盖当前数据）。继续？', { title: '恢复数据备份' }))) return;
      b.classList.add('is-busy');
      try { const r = await api('/api/backup/restore', { file: b.dataset.bkr });
        toast(r.message, !r.ok); } catch (e) { showError(e); }
      finally { b.classList.remove('is-busy'); }
    });
    $('bkTable').querySelectorAll('[data-bkd]').forEach(b => b.onclick = async () => {
      if (!(await tdConfirm('确定删除这个备份文件？', { title: '删除备份文件', danger: true }))) return;
      try { const r = await api('/api/backup/delete', { file: b.dataset.bkd });
        toast(r.message, !r.ok); if (r.ok) loadBackup(); } catch (e) { showError(e); }
    });
    // 只有一份（未设副本）时给出醒目提示：本机磁盘损坏将同时丢失数据与备份
    $('bkTip').className = cfg.mirror_dir ? 'hint' : 'hint bk-warn';
    $('bkTip').textContent = (cfg.mirror_dir
      ? '多副本已启用：每次备份会同时复制到 ' + cfg.mirror_dir + '。'
      : '注意：当前只有本机一份备份。建议把「副本目录」设为 OneDrive 或移动硬盘，本机磁盘损坏时才不会同时丢失数据与备份。')
      + '恢复会解压到 data\\restore-时间戳 目录，不会覆盖当前数据；关闭程序后手动替换 data 目录即可切换。';
    if (overdue && !S.bkWarned) {
      S.bkWarned = 1;
      toast('数据已超过 ' + cfg.interval_hours + ' 小时未备份，建议到「系统设置 → 数据备份」立即备份', true);
    }
  } catch (e) { showError(e); }
}

async function runBackup(mode) {
  const btn = mode === 'full' ? $('btnBkRun') : $('btnBkRunDb');
  btn.classList.add('is-busy');
  try {
    const r = await api('/api/backup/run', { mode });
    toast(r.message, !r.ok);
    await loadBackup();
  } catch (e) { showError(e); }
  finally { btn.classList.remove('is-busy'); }
}

$('btnBkRun').onclick = () => runBackup('full');
$('btnBkRunDb').onclick = () => runBackup('db');
$('btnBkRefresh').onclick = loadBackup;
$('btnBkSave').onclick = async () => {
  const body = { backup: {
    enabled: $('bkEnabled').checked,
    interval_hours: +$('bkInterval').value || 24,
    full_every_days: +$('bkFullDays').value || 7,
    keep: +$('bkKeep').value || 7,
    keep_full: +$('bkKeepFull').value || 4,
    dest_dir: $('bkDest').value.trim(),
    mirror_dir: $('bkMirror').value.trim(),
    encrypt: $('bkEncrypt').checked,
    include_secrets: $('bkSecrets').checked
  } };
  try { const r = await api('/api/settings', body);
    toast(r.message || '备份设置已保存', !r.ok); if (r.ok) loadBackup(); } catch (e) { showError(e); }
};

/* ============================================================
   O AI 收款识别（2026-11-15）
   上传 → 本地语义解析（可选 AI 模型增强）→ 逐条核对修正 → 确认入账
   原则：识别结果只是「候选」，任何写入都必须经过人工勾选与校验。
   ============================================================ */
S.ai = { rows: [], meta: null, status: null, importId: 0, fileName: '', busy: false };

const AI_TYPE_LABEL = { Advance: '预付款', Supplemental: '补充协议',
  'B/L payment': '提单款', Retention: '尾款', Other: '其他' };
const AI_TYPE_OPTS = ['Advance', 'Supplemental', 'B/L payment', 'Retention', 'Other'];
const AI_SYM = { USD: '$', CNY: '¥', EUR: '€', GBP: '£', JPY: 'JP¥' };

const aiAmt = (v, cur) => (v === null || v === undefined || isNaN(v)) ? '—'
  : (AI_SYM[cur] || (cur ? cur + ' ' : '')) +
    Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const aiPct = v => v ? Math.round(v * 100) + '%' : '—';
const aiCurOf = () => (S.pay && S.pay.summary ? S.pay.summary.currency : 'USD');

async function loadAiStatus() {
  try {
    const d = await api('/api/payments/ai/status');
    S.ai.status = d;
    const ai = d.ai || {};
    const tag = $('aiEngineTag');
    if (tag) {
      const ocrReady = (d.ocr || {}).ready;
      tag.textContent = ai.ready ? ('本地 + ' + (ai.provider || ai.model || 'AI'))
        : (ocrReady ? '本地引擎 + OCR' : '本地引擎');
      tag.className = 'tag ' + (ai.ready ? 'success' : 'neutral');
      tag.title = ai.ready ? '本地引擎优先，模型仅在置信度不足时补位'
        : '全部在本机识别，单据不外发';
    }
    if ($('aiDropHint')) {
      const ocr = d.ocr || {};
      const ocrTxt = ocr.ready
        ? '图片 OCR 就绪（' + (ocr.providers || []).map(x => (ocr.label || {})[x] || x).join(' / ') + '）'
        : '图片需先装 OCR（点开下方引擎设置看说明）';
      $('aiDropHint').textContent =
        'Excel / CSV / Word / PDF / 文本 / 图片，单个 ≤ ' + d.max_mb + ' MB · ' + ocrTxt;
    }
    if ($('aiEnabled')) {
      $('aiEnabled').checked = !!ai.enabled;
      $('aiEndpoint').value = ai.endpoint || '';
      $('aiModel').value = ai.model || '';
      $('aiKey').placeholder = ai.key_set ? '已保存密钥，留空表示不修改' : '填写后加密保存到本机';
      $('aiCfgState').textContent = ai.enabled
        ? (ai.ready ? (ai.provider || 'AI') + ' 已接入 · ' + (ai.model || '') : 'AI 已开启，但缺少密钥或接口地址')
        : '本地引擎 · AI 未启用';
      $('aiCfgStatus').textContent = ai.key_set ? '密钥已加密保存' : '未设置密钥';
    }
  } catch (e) { /* 不阻断收付款主流程 */ }
}

async function loadAiHistory() {
  const box = $('aiHist');
  if (!box) return;
  try {
    const d = await api('/api/payments/ai/history?limit=6');
    if (!d.items || !d.items.length) {
      box.innerHTML = '<div class="ai-hist-empty">还没有识别记录。上传一份对账单或银行流水即可自动提取收款。</div>';
      return;
    }
    box.innerHTML = d.items.map(x => {
      const tone = x.status === 'committed' ? 'success' : x.status === 'failed' ? 'danger'
        : x.status === 'empty' ? 'neutral' : 'progress';
      const when = String(x.created_at || '').replace('T', ' ').slice(0, 16);
      return '<div class="ai-hist-row">' +
        '<div class="ai-hf"><b title="' + esc(x.file_name) + '">' + esc(cut(x.file_name, 44)) + '</b>' +
        '<span>' + esc(when) + ' · ' + x.rows_found + ' 条识别 · ' +
        (x.engine === 'local+ai' ? '本地+AI' : '本地引擎') + '</span></div>' +
        '<div class="ai-ha"><span class="tag ' + tone + '">' + esc(x.status_label) + '</span>' +
        '<span class="ai-amt">' + (x.total_amount ? aiAmt(x.total_amount, x.currency) : '—') + '</span>' +
        '<button class="btn btn-sm" data-ai-file="' + x.id + '">原件</button>' +
        (x.rows_found ? '<button class="btn btn-sm" data-ai-again="' + x.id + '">复核</button>' : '') +
        '</div></div>';
    }).join('');
  } catch (e) {
    box.innerHTML = '<div class="ai-hist-empty">识别记录读取失败：' + esc(e.message || e) + '</div>';
  }
}

/* ---------- 识别结果：核对表 ---------- */
function aiShow(res) {
  S.ai.rows = (res.rows || []).map(r => Object.assign({}, r));
  S.ai.meta = res;
  S.ai.importId = res.import_id || 0;
  S.ai.fileName = res.file_name || '';
  S.ai.contractId = S.payId;
  const s = res.summary || {};
  const avg = (() => {
    const sel = S.ai.rows.filter(r => r.selected);
    return sel.length ? sel.reduce((a, r) => a + (+r.confidence || 0), 0) / sel.length : 0;
  })();
  const warn = (res.warnings || []).length
    ? '<div class="ai-warn">' + res.warnings.map(w => esc(w)).join('') +
      (res.skipped && res.skipped.length ? '<ul>' + res.skipped.slice(0, 6).map(x =>
        '<li>第 ' + x.line + ' 行：' + esc(x.reason) + '</li>').join('') + '</ul>' : '') +
      '</div>' : '';

  const contractHtml = aiContractHtml(res.contract);

  if (!S.ai.rows.length) {
    // 只有合同金额、没有收款流水：这不是失败，走另一套展示
    $('aiResult').innerHTML =
      '<div class="ai-head"><h3>识别结果 · ' + esc(cut(res.file_name || '', 40)) + '</h3>' +
      '<span class="hint">' + (/^ocr:/.test(res.method || '') ? '图片已 OCR 转文字' : '文件已解析') +
      ' · 没有收款明细</span></div>' + contractHtml +
      '<div class="ai-empty">这份文件里没有收款流水' +
      (res.contract && res.contract.found
        ? '，但识别到了合同总金额，确认后可一键填入合同。'
        : '，也没有找到合同总金额。') + '</div>' +
      (res.text_preview
        ? '<details class="ai-skip"><summary>查看已提取文本（核对 OCR 是否读对）</summary>' +
          '<pre class="ai-pre">' + esc(res.text_preview) + '</pre></details>' : '');
    aiBindContract();
    return;
  }

  $('aiResult').innerHTML =
    '<div class="ai-head"><h3>识别结果 · ' + esc(cut(res.file_name || '', 40)) + '</h3>' +
    '<span class="hint">共 ' + (res.tables || 0) + ' 张表；改正后点「确认导入」写入收款记录</span></div>' +
    contractHtml +
    '<div class="ai-sum">' +
      '<div class="ai-kpi"><span>识别笔数</span><b>' + S.ai.rows.length + '</b><em>可勾选后逐条修正</em></div>' +
      '<div class="ai-kpi ok"><span>已选金额</span><b id="aiSelAmt">' +
        (s.total ? aiAmt(s.total, s.primary_currency) : '—') + '</b>' +
        '<em id="aiSelCur">' + esc(s.primary_currency || '未标注币种') + '</em></div>' +
      '<div class="ai-kpi"><span>平均置信度</span><b>' + aiPct(avg) + '</b><em>低置信度请重点核对</em></div>' +
      '<div class="ai-kpi warn"><span>已跳过行</span><b>' + (res.skipped_total || 0) + '</b>' +
        '<em>合计 / 余额 / 负数等</em></div>' +
    '</div><div class="ai-types" id="aiTypes"></div>' + warn +
    '<div class="table-wrap ai-table-wrap"><table class="table ai-table" id="aiTable">' +
      '<thead><tr><th class="ai-c"><input type="checkbox" id="aiAll" aria-label="全选"></th>' +
      '<th>#</th><th>日期</th><th>款项类型</th><th>批次</th><th>银行流水号</th>' +
      '<th class="num">金额</th><th>付款方 / 摘要</th><th>置信度</th><th></th></tr></thead>' +
      '<tbody>' + S.ai.rows.map(aiRowHtml).join('') + '</tbody></table></div>' +
    aiSkippedHtml(res) +
    '<div class="ai-foot"><div class="ai-foot-l" id="aiSelInfo"></div>' +
      '<div class="ai-foot-r">' +
        '<select class="select" id="aiBulkType" aria-label="批量设置款项类型">' +
          '<option value="">批量设置类型…</option>' +
          AI_TYPE_OPTS.map(t => '<option value="' + t + '">' + AI_TYPE_LABEL[t] + '</option>').join('') +
        '</select>' +
        '<button class="btn btn-sm" id="btnAiBulk">应用到已选</button>' +
        '<button class="btn" id="btnAiDiscard">放弃</button>' +
        '<button class="btn btn-primary" id="btnAiCommit">确认导入</button>' +
      '</div></div>';

  aiBindTable();
  aiRecalc();
  aiBindContract();
}

/* ---------- 合同总金额：识别 → 核对 → 一键填入 ---------- */
function aiContractHtml(c) {
  if (!c || !c.found || !c.best) return '';
  const b = c.best;
  const label = b.field === 'supplemental_value' ? '补充协议额' : '合同原值';
  const conf = b.confidence >= 0.85 ? 'high' : b.confidence >= 0.6 ? 'medium' : 'low';
  const sum = (S.pay && S.pay.summary) || {};
  const curNow = sum[b.field === 'supplemental_value' ? 'supplemental_value' : 'original_value'];
  const diff = (curNow || curNow === 0) ? (+b.value - +curNow) : null;
  const diffTxt = diff === null ? '' :
    (Math.abs(diff) < 0.005 ? '与当前值一致'
      : (diff > 0 ? '比当前多 ' : '比当前少 ') + aiAmt(Math.abs(diff), b.currency || sum.currency));
  const alts = (c.candidates || []).slice(1).filter(x =>
    Math.abs(x.value - b.value) > 0.005 || (x.currency || '') !== (b.currency || ''));
  return '<div class="ai-contract" data-ai-contract="1">' +
    '<div class="ai-contract-main">' +
      '<div class="ai-contract-top"><span class="ai-contract-k">合同总金额</span>' +
        '<b class="ai-contract-v">' + aiAmt(b.value, b.currency) + '</b>' +
        '<span class="ai-conf ' + conf + '">置信度 ' + aiPct(b.confidence) + '</span>' +
        '<span class="ai-contract-f">拟填入：' + label + '</span></div>' +
      '<div class="ai-contract-ev" title="' + esc(b.evidence) + '">原文依据：' + esc(cut(b.evidence, 96)) + '</div>' +
      (diffTxt ? '<div class="ai-contract-d">' + esc(diffTxt) + '</div>' : '') +
      (alts.length ? '<div class="ai-contract-d">其他候选：' +
        alts.map(x => esc(aiAmt(x.value, x.currency)) + '（' + esc(x.matched) + '）').join('　') +
        '　—— 若上面选错，请手动改合同金额</div>' : '') +
    '</div>' +
    '<div class="ai-contract-act">' +
      '<button class="btn btn-sm" data-ai-skipc="1">忽略</button>' +
      '<button class="btn btn-sm btn-primary" data-ai-apply="' + b.field + '" data-v="' + b.value +
        '" data-c="' + esc(b.currency || '') + '">填入' + label + '</button>' +
    '</div></div>';
}

function aiBindContract() {
  const box = $('aiResult');
  if (!box) return;
  box.querySelectorAll('[data-ai-apply]').forEach(b => { b.onclick = () => aiApplyContract(b); });
  box.querySelectorAll('[data-ai-skipc]').forEach(b => {
    b.onclick = () => { const c = b.closest('[data-ai-contract]'); if (c) c.remove(); };
  });
}

async function aiApplyContract(btn) {
  if (!S.payId) return toast('请先选择合同', true);
  if (S.ai.contractId && S.ai.contractId !== S.payId) {
    return toast('合同已切换，请重新识别后再填入（避免写错合同）', true);
  }
  const field = btn.dataset.aiApply;
  const value = +btn.dataset.v;
  const currency = btn.dataset.c || '';
  const label = field === 'supplemental_value' ? '补充协议额' : '合同原值';
  if (!(await tdConfirm('确认把' + label + '改为 ' + aiAmt(value, currency) + '？\n改动会立即影响收款进度、未收金额与到期提醒。', { title: '覆盖合同金额' }))) return;
  const old = btn.textContent;
  btn.disabled = true; btn.textContent = '写入中…';
  try {
    const r = await api('/api/payments/ai/apply-contract',
      { contract_id: S.payId, field: field, value: value, currency: currency });
    toast(r.message, !r.ok);
    if (r.ok) {
      const box = document.querySelector('[data-ai-contract]');
      if (box) {
        box.classList.add('applied');
        box.querySelectorAll('[data-ai-apply]').forEach(b => { b.disabled = true; b.textContent = '已填入'; });
      }
      await loadPaymentDetail(S.payId);
      await loadAiHistory();
    }
  } catch (e) { showError(e); }
  finally { btn.disabled = false; if (btn.textContent === '写入中…') btn.textContent = old; }
}

function aiSkippedHtml(res) {
  const sk = res.skipped || [];
  if (!sk.length) return '';
  return '<details class="ai-skip"><summary>已跳过 ' + (res.skipped_total || sk.length) +
    ' 行（点开核对是否漏识别）</summary><ul>' +
    sk.map(x => '<li>第 ' + x.line + ' 行：' + esc(x.reason) +
      (x.text ? ' <code>' + esc(cut(x.text, 60)) + '</code>' : '') + '</li>').join('') +
    '</ul></details>';
}

function aiRowHtml(r, i) {
  const batches = (S.pay && S.pay.batches) || [];
  const batchOpts = '<option value="">—</option>' + batches.map(b =>
    '<option value="' + b.batch_no + '"' + (String(r.batch_no) === String(b.batch_no) ? ' selected' : '') +
    '>第 ' + b.batch_no + ' 批</option>').join('');
  const typeOpts = AI_TYPE_OPTS.map(t =>
    '<option value="' + t + '"' + (r.type === t ? ' selected' : '') + '>' +
    AI_TYPE_LABEL[t] + '</option>').join('');
  const issues = (r.issues || []).join('；');
  const confTxt = r.conf_label === 'high' ? '高' : r.conf_label === 'medium' ? '中' : '低';
  return '<tr data-ai-row="' + i + '"' + (r.selected ? '' : ' class="ai-tr-off"') + '>' +
    '<td class="ai-c"><input type="checkbox" data-ai-sel="' + i + '"' +
      (r.selected ? ' checked' : '') + ' aria-label="选择第 ' + (i + 1) + ' 条"></td>' +
    '<td class="t">' + (i + 1) + '<div class="ai-meta">行 ' + (r.line || '—') + '</div></td>' +
    '<td><input class="ai-cell ai-w118" type="date" data-ai-f="date" data-ai-i="' + i +
      '" value="' + esc(r.date || '') + '"></td>' +
    '<td><select class="ai-cell ai-w108" data-ai-f="type" data-ai-i="' + i + '">' + typeOpts + '</select></td>' +
    '<td><select class="ai-cell ai-w80" data-ai-f="batch_no" data-ai-i="' + i + '">' + batchOpts + '</select></td>' +
    '<td><input class="ai-cell ai-w140" data-ai-f="bank_ref" data-ai-i="' + i +
      '" value="' + esc(r.bank_ref || '') + '" placeholder="—">' +
      (issues ? '<div class="ai-issue" title="' + esc(issues) + '">' + esc(cut(issues, 16)) + '</div>' : '') +
      '</td>' +
    '<td class="num"><input class="ai-cell ai-w100" type="number" step="0.01" min="0" data-ai-f="amount" data-ai-i="' + i +
      '" value="' + (r.amount == null ? '' : r.amount) + '" aria-label="金额">' +
      '<div class="ai-meta">' + esc(r.currency || '未标注') + '</div></td>' +
    '<td><input class="ai-cell" data-ai-f="remark" data-ai-i="' + i +
      '" value="' + esc(r.remark || '') + '" aria-label="摘要"></td>' +
    '<td><span class="ai-conf ' + (r.conf_label || 'low') + '">' + confTxt + ' ' +
      aiPct(r.confidence) + '</span>' +
      (r.engine === 'llm' ? '<div class="ai-meta">AI 模型</div>' : '') + '</td>' +
    '<td><button class="ai-del" data-ai-del="' + i + '" title="移除该行">✕</button></td></tr>';
}

function aiBindTable() {
  const all = $('aiAll');
  if (all) all.onchange = () => {
    S.ai.rows.forEach(r => { r.selected = all.checked; });
    aiRerender();
  };
  const bulk = $('btnAiBulk');
  if (bulk) bulk.onclick = () => {
    const t = $('aiBulkType').value;
    if (!t) return toast('请先选择要应用的款项类型', true);
    let n = 0;
    S.ai.rows.forEach(r => { if (r.selected) { r.type = t; n++; } });
    if (!n) return toast('请先勾选记录', true);
    aiRerender();
    toast('已把 ' + n + ' 条记录的款项类型设为' + AI_TYPE_LABEL[t]);
  };
  const disc = $('btnAiDiscard');
  if (disc) disc.onclick = () => {
    S.ai.rows = []; S.ai.meta = null; S.ai.importId = 0;
    $('aiResult').innerHTML = '';
  };
  const commit = $('btnAiCommit');
  if (commit) commit.onclick = aiCommit;
}

function aiOnEdit(e) {
  const el = e.target;
  if (el.dataset && el.dataset.aiSel !== undefined) {
    const i = +el.dataset.aiSel;
    if (S.ai.rows[i]) {
      S.ai.rows[i].selected = el.checked;
      const tr = el.closest('tr');
      if (tr) tr.classList.toggle('ai-tr-off', !el.checked);
      aiRecalc();
    }
    return;
  }
  const f = el.dataset ? el.dataset.aiF : '';
  if (!f) return;
  const i = +el.dataset.aiI;
  const r = S.ai.rows[i];
  if (!r) return;
  if (f === 'amount') {
    r.amount = el.value === '' ? 0 : Math.max(0, +el.value || 0);
  } else if (f === 'batch_no') {
    r.batch_no = el.value === '' ? null : +el.value;
  } else if (f === 'type') {
    r.type = el.value;
    r.type_label = AI_TYPE_LABEL[el.value] || '';
  } else {
    r[f] = el.value;
  }
  aiRecalc();
}

function aiRerender() {
  const tbody = $('aiTable') ? $('aiTable').querySelector('tbody') : null;
  if (!tbody) return;
  tbody.innerHTML = S.ai.rows.map(aiRowHtml).join('');
  const all = $('aiAll');
  if (all) all.checked = S.ai.rows.length > 0 && S.ai.rows.every(r => r.selected);
  aiRecalc();
}

function aiRenderTypes() {
  const box = $('aiTypes');
  if (!box) return;
  const sel = S.ai.rows.filter(r => r.selected);
  if (!sel.length) { box.innerHTML = ''; return; }
  const agg = {};
  sel.forEach(r => {
    const k = r.type || 'Other';
    const c = r.currency || '未标注';
    agg[k] = agg[k] || { n: 0, byCur: {} };
    agg[k].n++;
    agg[k].byCur[c] = (agg[k].byCur[c] || 0) + (+r.amount || 0);
  });
  box.innerHTML = Object.keys(agg).map(k => {
    const a = agg[k];
    const amt = Object.keys(a.byCur).map(c => aiAmt(a.byCur[c], c === '未标注' ? '' : c)).join(' + ');
    return '<span class="ai-type-chip"><i class="ai-tdot t-' + k.replace(/[^A-Za-z]/g, '') + '"></i>' +
      AI_TYPE_LABEL[k] + ' <b>' + a.n + '</b> 笔 <em>' + amt + '</em></span>';
  }).join('');
}

function aiRecalc() {
  aiRenderTypes();
  const sel = S.ai.rows.filter(r => r.selected);
  const byCur = {};
  sel.forEach(r => {
    const c = r.currency || '未标注';
    byCur[c] = (byCur[c] || 0) + (+r.amount || 0);
  });
  const parts = Object.keys(byCur).map(c => aiAmt(byCur[c], c === '未标注' ? '' : c));
  const label = parts.length ? parts.join(' + ') : '—';
  const info = $('aiSelInfo');
  if (info) {
    info.innerHTML = '已选 <b>' + sel.length + '</b> 笔 · 合计 <b>' + label + '</b>' +
      (parts.length > 1 ? ' <span class="hint">（多币种不相加）</span>' : '');
  }
  const kpi = $('aiSelAmt');
  if (kpi) kpi.textContent = label;
  const kcur = $('aiSelCur');
  if (kcur) kcur.textContent = parts.length > 1 ? '多币种分别列示' : (Object.keys(byCur)[0] || '未标注币种');
  const btn = $('btnAiCommit');
  if (btn) {
    btn.textContent = '确认导入 ' + sel.length + ' 笔';
    btn.disabled = !sel.length;
  }
}

async function aiCommit() {
  const sel = S.ai.rows.filter(r => r.selected);
  if (!sel.length) return toast('请先勾选要导入的记录', true);
  if (S.ai.contractId && S.ai.contractId !== S.payId) {
    return toast('合同已切换，请重新识别后再导入（避免写错合同）', true);
  }
  const btn = $('btnAiCommit');
  const old = btn.textContent;
  btn.disabled = true; btn.classList.add('is-busy'); btn.textContent = '写入中…';
  try {
    const r = await api('/api/payments/ai/commit',
      { contract_id: S.payId, import_id: S.ai.importId, rows: sel });
    toast(r.message, !r.ok);
    if (r.ok) {
      const cur = aiCurOf();
      S.ai.rows = []; S.ai.meta = null; S.ai.importId = 0;
      $('aiResult').innerHTML = '<div class="ai-done">已导入 <b>' + r.inserted +
        '</b> 笔收款，合计 <b>' + aiAmt(r.total, cur) + '</b>' +
        (r.skipped && r.skipped.length ? '，跳过 ' + r.skipped.length + ' 条重复记录' : '') +
        '。收款进度、未收金额与到期提醒已按新数据重算。</div>';
      await loadPaymentDetail(S.payId);
      await loadAiHistory();
    }
  } catch (e) { showError(e); }
  finally {
    btn.disabled = false; btn.classList.remove('is-busy'); btn.textContent = old;
    aiRecalc();
  }
}

/* ---------- 识别失败：明确原因 + 建议 + 文本核查 ---------- */
function aiFail(r) {
  r = r || {};
  S.ai.rows = []; S.ai.meta = null; S.ai.importId = r.import_id || 0;
  window.__aiFacts = r.facts || null;
  const raw = r.raw_text || r.text_preview || '';
  const pre = raw
    ? '<pre class="ai-pre" id="aiPreBox" hidden>' + esc(r.text_preview || raw) + '</pre>' : '';
  const ocr = (S.ai.status && S.ai.status.ocr) || {};
  const ocrTip = (r.code === 'need_ocr' || r.code === 'ocr_failed')
    ? '<p class="hint">当前 OCR：' + (ocr.ready
        ? '已就绪（' + (ocr.providers || []).join(' / ') + '）'
        : '未安装 · 可执行 <code>pip install rapidocr onnxruntime</code> 后重启程序') + '</p>'
    : '';
  const missing = (r.missing || []).join('、');
  $('aiResult').innerHTML =
    '<div class="ai-fail"><div class="ai-fail-ic">!</div><div class="ai-fail-body">' +
      '<b>识别失败：' + esc(r.message || '未能从文档中提取收款记录') + '</b>' +
      '<p>' + esc(r.hint || '请换一份文件重试，或手动新增收款记录。') + '</p>' + ocrTip +
      (r.file_name ? '<p class="hint">文件：' + esc(r.file_name) +
        (r.code ? ' · 原因码 ' + esc(r.code) : '') + '</p>' : '') +
      '<div class="ai-fail-acts">' +
        (raw ? '<button class="btn btn-sm" id="btnAiShowText">查看已提取文本</button>' : '') +
        (raw ? '<button class="btn btn-sm" id="btnAiEditText">改原文重解析</button>' : '') +
        '<button class="btn btn-sm btn-primary" id="btnAiManual">手动补录这条收款</button>' +
        (r.import_id ? '<button class="btn btn-sm" id="btnAiOpenFile">打开原件</button>' : '') +
        '<button class="btn btn-sm" id="btnAiRetry">重新选择文件</button>' +
      '</div>' + pre +
      (raw ? '<div class="ai-fb" id="aiFb" hidden>' +
        '<div class="ai-fb-head"><b>原文兜底</b><span class="hint">OCR 读错的地方可以直接改，改完点「重新解析」，不用重传图片</span></div>' +
        '<textarea class="input ai-fb-text" id="aiFbText" spellcheck="false" rows="10">' +
          esc(raw.slice(0, 20000)) + '</textarea>' +
        '<div class="ai-fb-acts">' +
          '<button class="btn btn-primary btn-sm" id="btnAiReparse">重新解析</button>' +
          '<button class="btn btn-sm" id="btnAiFillManual">改用表单补录</button>' +
          '<span class="hint" id="aiFbState">' + (missing ? '缺：' + esc(missing) : '') + '</span>' +
        '</div></div>' : '') +
      '<div class="ai-fb" id="aiManualBox" hidden>' + aiManualForm() + '</div>' +
    '</div></div>';

  const st = $('btnAiShowText');
  if (st) st.onclick = () => {
    const box = $('aiPreBox');
    box.hidden = !box.hidden;
    st.textContent = box.hidden ? '查看已提取文本' : '收起文本';
  };
  const et = $('btnAiEditText');
  if (et) et.onclick = () => {
    const box = $('aiFb');
    if (!box) return;
    box.hidden = !box.hidden;
    if (!box.hidden) $('aiFbText').focus();
  };
  const mb = $('btnAiManual');
  if (mb) mb.onclick = () => aiManualOpen(r);
  const fm = $('btnAiFillManual');
  if (fm) fm.onclick = () => aiManualOpen(r);
  const of = $('btnAiOpenFile');
  if (of) of.onclick = () => window.open('/api/payments/ai/file?id=' + r.import_id, '_blank');
  const rp = $('btnAiReparse');
  if (rp) rp.onclick = () => aiReparse(r);
  const rt = $('btnAiRetry');
  if (rt) rt.onclick = () => $('aiFile').click();
  aiManualBind();
}

/* 手动补录表单：识别彻底失败时的最后一道门，能直接入库 */function aiManualForm() {
  const types = [['Advance', '预付款'], ['B/L payment', '提单款'],
    ['Retention', '尾款'], ['Supplemental', '补充协议'], ['Other', '其他']];
  return '<div class="ai-fb-head"><b>手动补录</b>' +
    '<span class="hint">按回单填日期与金额即可入库；金额大写会用来交叉校验</span></div>' +
    '<div class="ai-manual-grid">' +
      '<label class="field"><span>收款日期 *</span>' +
        '<input class="input" id="amDate" type="date"></label>' +
      '<label class="field"><span>金额 *</span>' +
        '<input class="input" id="amAmount" type="text" inputmode="decimal" placeholder="988000.00"></label>' +
      '<label class="field"><span>币种</span><select class="input" id="amCur">' +
        '<option value="CNY">CNY 人民币</option><option value="USD">USD 美元</option>' +
        '<option value="EUR">EUR 欧元</option><option value="GBP">GBP 英镑</option>' +
        '<option value="JPY">JPY 日元</option></select></label>' +
      '<label class="field"><span>款项类型</span><select class="input" id="amType">' +
        types.map(t => '<option value="' + t[0] + '">' + t[1] + '</option>').join('') +
        '</select></label>' +
      '<label class="field"><span>银行流水号</span>' +
        '<input class="input" id="amRef" placeholder="选填，用于去重"></label>' +
      '<label class="field"><span>付款方</span>' +
        '<input class="input" id="amPayer" placeholder="选填"></label>' +
    '</div>' +
    '<div class="ai-fb-acts">' +
      '<button class="btn btn-primary btn-sm" id="btnAmSave">保存这条收款</button>' +
      '<span class="hint" id="amState"></span>' +
    '</div>';
}

function aiManualOpen(prefill) {
  const box = $('aiManualBox');
  if (!box) return;
  box.hidden = false;
  // 能猜到的一律预填，减少手敲：金额、日期、类型、流水号
  const f = (window.__aiFacts && window.__aiFacts) || null;
  const guessAmt = (prefill && prefill.missing && prefill.missing.indexOf('金额') >= 0)
    ? '' : (S.ai.meta && S.ai.meta.total ? String(S.ai.meta.total) : '');
  if (guessAmt && !$('amAmount').value) $('amAmount').value = guessAmt;
  if (!f) return;
  if (f.date && !$('amDate').value) $('amDate').value = f.date;
  if (f.amount && !$('amAmount').value) $('amAmount').value = f.amount;
  if (f.currency) $('amCur').value = f.currency;
  if (f.ref && !$('amRef').value) $('amRef').value = f.ref;
  if (f.payer && !$('amPayer').value) $('amPayer').value = f.payer;
  box.scrollIntoView({ block: 'nearest' });
  $('amAmount').focus();
}

function aiManualBind() {
  const b = $('btnAmSave');
  if (!b) return;
  b.onclick = async () => {
    const date = ($('amDate').value || '').trim();
    const amount = ($('amAmount').value || '').replace(/[^\d.\-]/g, '');
    const msg = $('amState');
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) { msg.textContent = '请填收款日期'; return; }
    if (!amount || !(+amount > 0)) { msg.textContent = '请填大于 0 的金额'; return; }
    b.disabled = true; msg.textContent = '正在写入…';
    try {
      const r = await api('/api/payments/ai/commit', {
        contract_id: S.payId, import_id: S.ai.importId || 0,
        rows: [{ date: date, amount: +amount, type: $('amType').value,
          bank_ref: $('amRef').value.trim(), remark: '手动补录',
          payer: $('amPayer').value.trim(), currency: $('amCur').value,
          confidence: 1, selected: true }] });
      if (!r.ok) { msg.textContent = r.message || '写入失败'; b.disabled = false; return; }
      msg.textContent = r.message || '已写入';
      toast(r.message || '已补录 1 条收款');
      $('aiResult').innerHTML = '';
      loadAiHistory();
      if (typeof loadPay === 'function') loadPay();
    } catch (e) { msg.textContent = '写入失败：' + (e.message || e); }
    b.disabled = false;
  };
}

/* 原文兜底：把用户改过的文本重新解析（不重传图片） */
async function aiReparse(prev) {
  const box = $('aiFbText');
  const txt = box ? box.value.trim() : '';
  const msg = $('aiFbState');
  if (!txt) { if (msg) msg.textContent = '文本为空'; return; }
  if (msg) msg.textContent = '正在重新解析…';
  try {
    const r = await api('/api/payments/ai/parse-text', {
      contract_id: S.payId, text: txt,
      file_name: (prev && prev.file_name) || S.ai.fileName || '手工文本',
      import_id: (prev && prev.import_id) || 0 });
    if (!r.ok) {
      if (msg) msg.textContent = r.hint || r.message || '仍未解析出记录';
      toast(r.message || '仍未解析出记录', true);
      return;
    }
    aiShow(Object.assign({}, r, { import_id: (prev && prev.import_id) || r.import_id }));
    toast(r.message || '已重新解析');
  } catch (e) {
    if (msg) msg.textContent = '解析失败：' + (e.message || e);
  }
}

/* ---------- 上传与识别 ---------- */
const AI_STEPS = ['读取文件', '解析表格结构', '对齐字段语义', '汇总金额'];

async function aiRun(file, useAi) {
  if (!file || S.ai.busy) return;
  if (!S.payId) return toast('请先创建或导入合同，再识别收款', true);
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  const st = S.ai.status || {};
  const allowed = (st.formats || []).map(f => f.ext);
  const limitMb = st.max_mb || 20;
  if (allowed.length && allowed.indexOf(ext) < 0) {
    return aiFail({ message: '暂不支持 .' + ext + ' 格式', file_name: file.name,
      hint: '可识别：' + allowed.map(x => x.toUpperCase()).join(' / ') +
        '。图片与扫描件请先 OCR 成文本，或改用银行导出的流水。', code: 'unsupported_ext' });
  }
  if (file.size > limitMb * 1048576) {
    return aiFail({ message: '文件超过 ' + limitMb + ' MB', file_name: file.name,
      hint: '请拆分后分批上传，或只导出需要的日期区间。', code: 'too_large' });
  }

  S.ai.busy = true;
  S.ai.fileName = file.name;
  $('aiResult').innerHTML = '';
  $('aiDrop').classList.add('busy');
  $('aiProgress').hidden = false;
  let step = 0;
  const paint = () => {
    $('aiProgressText').textContent = AI_STEPS[step] + '…';
    $('aiSteps').textContent = (step + 1) + ' / ' + AI_STEPS.length;
  };
  paint();
  const timer = setInterval(() => {
    if (step < AI_STEPS.length - 1) { step++; paint(); }
  }, 520);
  const stop = () => {
    clearInterval(timer);
    $('aiProgress').hidden = true;
    $('aiDrop').classList.remove('busy');
    S.ai.busy = false;
  };
  try {
    const b64 = await fileToBase64(file);
    const res = await api('/api/payments/ai/extract', {
      contract_id: S.payId, file_name: file.name,
      data_base64: b64, use_ai: !!useAi });
    stop();
    if (res.ok) { aiShow(res); loadAiHistory(); }
    else aiFail(res);
  } catch (e) {
    stop();
    aiFail({ message: '识别请求未完成：' + (e.message || e), file_name: file.name,
      hint: '请确认程序仍在运行；若文件较大可拆分后再上传。', code: 'request_failed' });
  }
}

async function aiReopen(iid) {
  try {
    const d = await api('/api/payments/ai/detail?id=' + iid);
    if (!d.ok) return toast(d.message || '记录不存在', true);
    const it = d.item;
    const rows = (it.rows_json || []).map(r => Object.assign({}, r));
    if (!rows.length) return toast('这次识别没有可复核的记录', true);
    aiShow({ ok: true, file_name: it.file_name, import_id: it.id,
      rows: rows, summary: {
        total: rows.filter(r => r.selected).reduce((a, r) => a + (+r.amount || 0), 0),
        primary_currency: it.currency || rows[0].currency || '',
        selected: rows.filter(r => r.selected).length },
      warnings: ['这是历史识别结果，原件仍在本机；核对后可直接导入'],
      skipped: [], skipped_total: 0, tables: 1 });
  } catch (e) { showError(e); }
}

/* ---------- 引擎设置 ---------- */
async function aiSaveCfg() {
  const body = { enabled: $('aiEnabled').checked,
    endpoint: $('aiEndpoint').value.trim(),
    model: $('aiModel').value.trim() };
  const key = $('aiKey').value.trim();
  if (key) body.api_key = key;
  try {
    const r = await api('/api/payments/ai/settings', body);
    toast(r.message, !r.ok);
    if (r.ok) { $('aiKey').value = ''; await loadAiStatus(); }
  } catch (e) { showError(e); }
}

/* ---------- 绑定 ---------- */
(function initAiPanel() {
  const drop = $('aiDrop');
  if (!drop) return;
  drop.onclick = e => {
    if (e.target.closest('#btnAiPick')) return;
    $('aiFile').click();
  };
  drop.onkeydown = e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('aiFile').click(); }
  };
  $('btnAiPick').onclick = e => { e.stopPropagation(); $('aiFile').click(); };
  const mt = $('btnAiManualTop');
  if (mt) mt.onclick = () => {
    if (!S.payId) return toast('请先创建或导入合同，再补录收款', true);
    window.__aiFacts = null;
    $('aiResult').innerHTML = '<div class="ai-fb" id="aiManualBox">' + aiManualForm() + '</div>';
    aiManualBind();
    $('amDate').focus();
    $('aiResult').scrollIntoView({ block: 'nearest' });
  };
  $('aiFile').onchange = e => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (f) aiRun(f, false);
  };
  ['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => {
    e.preventDefault(); e.stopPropagation(); drop.classList.add('drag-on');
  }));
  ['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => {
    e.preventDefault(); e.stopPropagation(); drop.classList.remove('drag-on');
  }));
  drop.addEventListener('drop', e => {
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) aiRun(f, false);
  });
  const res = $('aiResult');
  res.addEventListener('input', aiOnEdit);
  res.addEventListener('change', aiOnEdit);
  res.addEventListener('click', e => {
    const del = e.target.closest('[data-ai-del]');
    if (!del) return;
    const i = +del.dataset.aiDel;
    if (S.ai.rows[i]) {
      S.ai.rows.splice(i, 1);
      aiRerender();
    }
  });
  $('btnAiSaveCfg').onclick = aiSaveCfg;
  document.querySelectorAll('[data-ai-preset]').forEach(b => b.onclick = () => {
    const [u, m] = b.dataset.aiPreset.split('|');
    $('aiEndpoint').value = u; $('aiModel').value = m; $('aiEnabled').checked = true;
    toast('已填好地址和模型，粘贴密钥后点「保存设置」');
  });
  $('btnAiTest').onclick = async () => {
    const btn = $('btnAiTest');
    btn.disabled = true; $('aiCfgStatus').textContent = '正在测试…';
    try {
      const r = await api('/api/payments/ai/test', {});
      $('aiCfgStatus').textContent = r.message;
      toast(r.message, !r.ok);
    } catch (e) { showError(e); $('aiCfgStatus').textContent = '测试失败'; }
    finally { btn.disabled = false; }
  };
  $('btnAiClearKey').onclick = async () => {
    if (!(await tdConfirm('清除已保存的 AI 密钥？清除后 AI 增强将不可用（本地引擎不受影响）。', { title: '清除 AI 密钥', danger: true }))) return;
    try {
      const r = await api('/api/payments/ai/settings', { clear_key: true });
      toast(r.message, !r.ok); await loadAiStatus();
    } catch (e) { showError(e); }
  };
  $('aiHist').addEventListener('click', e => {
    const b = e.target.closest('[data-ai-file],[data-ai-again]');
    if (!b) return;
    if (b.dataset.aiFile) {
      window.open('/api/payments/ai/file?id=' + b.dataset.aiFile, '_blank');
    } else if (b.dataset.aiAgain) {
      aiReopen(+b.dataset.aiAgain);
    }
  });
})();


/* ============================================================
   M4 · 应用内多标签（2026-11-15）
   一个标签 = 视图 + 筛选条件 + 滚动位置 + 可选的详情对象。
   · 点左侧导航：在当前标签内跳转（浏览器式，不会无限开新标签）
   · Ctrl/⌘ + 点列表行：把该客户/询盘/项目开到新标签
   · 标签状态写 localStorage，刷新后恢复上次的工作现场
   ============================================================ */
const TAB_STORE = 'crm.tabs.v1';
const origGo = go;                 // 原 go()：只负责"切视图 + 拉数据"
S.tabs = [];
S.tabSeq = 1;
S.activeTabId = 0;
S.curDetail = null;

function activeTab() {
  return S.tabs.filter(t => t.id === S.activeTabId)[0] || null;
}

function noteDetail(kind, id, label) {
  S.curDetail = { kind: kind, id: id, label: label || '' };
  const t = activeTab();
  if (t) { t.detail = S.curDetail; persistTabs(); renderTabbar(); }
}

function snapTab() {
  const t = activeTab();
  if (!t) return;
  t.view = S.view;
  const root = $('view-' + S.view);
  const fields = {};
  if (root) {
    root.querySelectorAll('input[id],select[id],textarea[id]').forEach(el => {
      fields[el.id] = el.type === 'checkbox' ? el.checked : el.value;
    });
  }
  t.fields = fields;
  t.scroll = window.scrollY || (document.documentElement && document.documentElement.scrollTop) || 0;
  t.detail = S.curDetail || null;
}

function persistTabs() {
  try {
    localStorage.setItem(TAB_STORE, JSON.stringify({
      v: 1, active: S.activeTabId,
      tabs: S.tabs.map(t => ({ id: t.id, view: t.view, fields: t.fields || {},
                               scroll: t.scroll || 0, detail: t.detail || null }))
    }));
  } catch (e) { /* 隐私模式 / 配额满：标签仍在内存中可用 */ }
}

function restoreTabs() {
  try {
    const raw = localStorage.getItem(TAB_STORE);
    if (!raw) return false;
    const d = JSON.parse(raw);
    if (!d || d.v !== 1 || !Array.isArray(d.tabs) || !d.tabs.length) return false;
    S.tabs = d.tabs.map(t => ({
      id: +t.id || 0, view: t.view || 'dashboard', fields: t.fields || {},
      scroll: +t.scroll || 0, detail: t.detail || null
    })).filter(t => t.id);
    if (!S.tabs.length) return false;
    S.tabSeq = Math.max.apply(null, S.tabs.map(t => t.id)) + 1;
    S.activeTabId = S.tabs.some(t => t.id === d.active) ? d.active : S.tabs[0].id;
    return true;
  } catch (e) { return false; }
}

function tabTitle(t) {
  const base = (TITLES[t.view] || [t.view, ''])[0];
  const d = t.detail;
  if (!d) return base;
  const cut30 = s => { s = String(s || '').trim(); return s.length > 18 ? s.slice(0, 18) + '…' : s; };
  if (d.kind === 'customer') return '客户 · ' + (cut30(d.label) || ('#' + d.id));
  if (d.kind === 'inquiry') return '询盘 · ' + (cut30(d.label) || ('#' + d.id));
  if (d.kind === 'payproj') return '项目 · ' + (cut30(d.label) || ('#' + d.id));
  if (d.kind === 'todo') return '待办 · #' + d.id;
  return base;
}

function renderTabbar() {
  const box = $('tabbarList');
  if (!box) return;
  box.innerHTML = S.tabs.map(t => {
    const label = tabTitle(t);
    return '<div class="tab' + (t.id === S.activeTabId ? ' on' : '') + '" data-tab="' + t.id +
      '" role="tab" aria-selected="' + (t.id === S.activeTabId) + '" title="' + esc(label) + '">' +
      '<span class="tab-t">' + esc(label) + '</span>' +
      '<button class="tab-x" data-tabclose="' + t.id + '" aria-label="关闭标签">✕</button></div>';
  }).join('');
  box.querySelectorAll('[data-tab]').forEach(el => {
    el.onclick = e => { if (!e.target.closest('[data-tabclose]')) activateTab(+el.dataset.tab); };
  });
  box.querySelectorAll('[data-tabclose]').forEach(b => {
    b.onclick = e => { e.stopPropagation(); closeTab(+b.dataset.tabclose); };
  });
  const cur = box.querySelector('.tab.on');
  if (cur && cur.scrollIntoView) { try { cur.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (e) {} }
}

function reopenDetail(d) {
  if (!d || !d.kind) return;
  if (d.kind === 'inquiry') openInquiry(d.id);
  else if (d.kind === 'customer') openCustomer(d.id);
  else if (d.kind === 'todo') openTodo(d.id);
  else if (d.kind === 'payproj') selectPayProject(d.id);
}

function activateTab(id) {
  const t = S.tabs.filter(x => x.id === id)[0];
  if (!t) return;
  if (S.activeTabId !== id) snapTab();
  S.activeTabId = id;
  S.curDetail = t.detail || null;
  const root = $('view-' + t.view);
  if (root) {
    Object.keys(t.fields || {}).forEach(k => {
      const el = $(k);
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!t.fields[k];
      else el.value = t.fields[k];
    });
  }
  origGo(t.view);
  if (t.detail) reopenDetail(t.detail);
  renderTabbar();
  persistTabs();
  try {
    const y = t.scroll || 0;
    document.documentElement.scrollTop = y;
    if (document.body) document.body.scrollTop = y;
  } catch (e) {}
}

function openTab(view, detail) {
  snapTab();
  const t = { id: S.tabSeq++, view: view, fields: {}, scroll: 0, detail: detail || null };
  S.tabs.push(t);
  S.activeTabId = t.id;
  S.curDetail = t.detail;
  origGo(view);
  if (t.detail) reopenDetail(t.detail);
  renderTabbar();
  persistTabs();
}

function closeTab(id) {
  if (S.tabs.length <= 1) { toast('至少保留一个标签', true); return; }
  const i = S.tabs.map(t => t.id).indexOf(id);
  if (i < 0) return;
  const wasActive = S.activeTabId === id;
  S.tabs.splice(i, 1);
  if (wasActive) {
    const next = S.tabs[Math.min(i, S.tabs.length - 1)];
    S.activeTabId = 0;              // 强制 activateTab 走"切换"分支
    activateTab(next.id);
  } else { renderTabbar(); persistTabs(); }
}

/* go() 包装：视图跳转落在当前标签内，不再"整页替换" */
go = function (view) {
  // 兼容旧入口：附件资料库已并入「资料库」，落到对应页签
  if (view === 'attachments') { setDocPane('att', !document.getElementById('docPaneAtt')); view = 'documents'; }
  const t = activeTab();
  if (t && t.view !== view) {
    snapTab();
    t.view = view;
    t.detail = null;
    S.curDetail = null;
  }
  origGo(view);
  renderTabbar();
  persistTabs();
};

/* Ctrl / ⌘ + 点行：在新标签打开（拦在行自身 onclick 之前） */
document.addEventListener('click', function (e) {
  if (!(e.ctrlKey || e.metaKey)) return;
  const tr = e.target.closest('tr[data-inq],tr[data-cust],tr[data-payproj]');
  if (!tr) return;
  e.preventDefault();
  e.stopPropagation();
  const label = (tr.querySelector('.cell-main') || {}).textContent || '';
  if (tr.dataset.inq) openTab('inquiries', { kind: 'inquiry', id: +tr.dataset.inq, label: label });
  else if (tr.dataset.cust) openTab('customers', { kind: 'customer', id: +tr.dataset.cust, label: label });
  else if (tr.dataset.payproj) openTab('payments', { kind: 'payproj', id: +tr.dataset.payproj, label: label });
}, true);

$('tabNew').onclick = function () { openTab(S.view, null); };

/* 启动：优先恢复上次的工作现场 */
(function initTabs() {
  const restored = restoreTabs();
  if (!restored) {
    S.tabs = [{ id: S.tabSeq++, view: S.view, fields: {}, scroll: 0, detail: null }];
    S.activeTabId = S.tabs[0].id;
  }
  renderTabbar();
  const t = activeTab();
  if (t && t.view !== S.view) activateTab(t.id);
  else persistTabs();
})();

/* ============================================================
   M5 · 表格能力包（2026-11-15）
   把「一堆各自渲染的 <table>」变成有统一能力的网格：
     固定首列 · 列显示/顺序 · 行高密度 · 键盘导航 · 多选批量 · 视图记忆
   做法：不重写任何渲染函数——用 MutationObserver 监听 tbody，
         每次重绘后自动把能力挂回去；列配置存 localStorage，按表独立。
   边界：只调既有接口（inquiry/update、customer/stage、todo/update），
         批量 = 逐条调用，不新增后端、不改业务规则。
   ============================================================ */

const GRID_VER = 'crm.grid.v1';

const GRID_DEFS = {
  inqTable: {
    key: 'inquiries', rowAttr: 'data-inq', title: '询盘',
    bulk: [
      { t: 'select', label: '改状态', api: '/api/inquiry/update', field: 'status',
        opts: [['new', '待处理'], ['processing', '跟进中'], ['quoted', '已报价'],
               ['closed', '已成交'], ['junk', '无效']] },
      { t: 'export', label: '导出所选' }
    ]
  },
  custTable: {
    key: 'customers', rowAttr: 'data-cust', title: '客户',
    bulk: [
      { t: 'select', label: '改阶段', api: '/api/customer/stage', field: 'stage',
        opts: [['lead', '线索'], ['contacted', '已联系'], ['quoted', '已报价'],
               ['sample', '样品/打样'], ['contract', '合同'], ['won', '成交'],
               ['lost', '流失']] },
      { t: 'select', label: '改类型', api: '/api/customer/update', field: 'entity_type',
        opts: [['buyer', '终端客户'], ['logistics', '物流/货代'],
               ['supplier', '供应商'], ['unknown', '待判定']] },
      { t: 'export', label: '导出所选' }
    ]
  },
  todoTable: {
    key: 'todos', rowAttr: 'data-todo', title: '待办',
    bulk: [
      { t: 'action', label: '标记完成', api: '/api/todo/update', body: { status: 'done' } },
      { t: 'export', label: '导出所选' }
    ]
  },
  docTable: { key: 'documents', title: '文档' },
  attTable: { key: 'attachments', title: '附件' },
  payReceiptTable: { key: 'receipts', title: '收款' }
};

S.grid = S.grid || { store: null, sel: {} };

/* ---------------- 持久化 ---------------- */
function gridStore() {
  if (S.grid.store) return S.grid.store;
  try { S.grid.store = JSON.parse(localStorage.getItem(GRID_VER) || '{}') || {}; }
  catch (e) { S.grid.store = {}; }
  return S.grid.store;
}

function gridCfg(key) {
  const st = gridStore();
  if (!st[key]) st[key] = { hide: [], perm: null, dense: 'compact' };
  if (!st[key].hide) st[key].hide = [];
  if (!st[key].dense) st[key].dense = 'compact';
  return st[key];
}

function gridPersist() {
  try { localStorage.setItem(GRID_VER, JSON.stringify(gridStore())); } catch (e) {}
}

/* ---------------- 小工具 ---------------- */
const gridTable = tid => document.getElementById(tid);

const gridSelSet = key => {
  if (!S.grid.sel[key]) S.grid.sel[key] = [];
  return S.grid.sel[key];
};

const gridDefOf = table => (table ? GRID_DEFS[table.id] : null);

const gridVisibleView = table => {
  const v = table.closest ? table.closest('.view') : null;
  return !v || v.classList.contains('active');
};

const gridDataRows = (table, def) => {
  if (!def || !def.rowAttr) return [];
  return Array.prototype.filter.call(table.tBodies[0].rows,
    tr => tr.getAttribute(def.rowAttr) !== null);
};

const gridCells = tr => Array.prototype.filter.call(tr.children,
  c => !c.classList.contains('grid-c1'));

/* ---------------- 主流程 ---------------- */
function gridEnhance(tid) {
  const def = GRID_DEFS[tid];
  const table = gridTable(tid);
  if (!def || !table || !table.tHead || !table.tBodies[0]) return;
  if (table.dataset.gridBusy === '1') return;
  table.dataset.gridBusy = '1';
  try {
    gridApply(table, def);
    gridBar(table, def);
    gridBindKeys(table, def);
  } catch (e) {
    /* 任何异常都只影响增强，不影响表格本身 */
  } finally {
    setTimeout(() => { table.dataset.gridBusy = '0'; }, 0);
  }
}

function gridApply(table, def) {
  if (!table.tHead || !table.tHead.rows[0] || !table.tBodies[0]) return;
  const cfg = gridCfg(def.key);
  const headRow = table.tHead.rows[0];

  // 1) 多选列
  let selTh = headRow.querySelector('th[data-grid-selcol]');
  if (def.rowAttr && !selTh) {
    selTh = document.createElement('th');
    selTh.className = 'grid-c1';
    selTh.setAttribute('data-grid-selcol', '1');
    selTh.innerHTML = '<input type="checkbox" data-grid-all aria-label="全选当前页">';
    headRow.insertBefore(selTh, headRow.firstChild);
  } else if (!def.rowAttr && selTh) {
    selTh.remove();
    selTh = null;
  }

  // 2) 重新标记原始列号（每次重绘 DOM 都是新的）
  const heads = Array.prototype.filter.call(headRow.children,
    th => !th.hasAttribute('data-grid-selcol'));
  // 关键：只在「还没标记」时赋号。若每次都按当前 DOM 顺序重编号，
  // 一旦用户调过列顺序，下一次 gridApply（会被 MutationObserver 触发多次）
  // 就会把重排后的顺序当成原始顺序，perm 立刻错位，表现为「点 ↑↓ 没反应」。
  heads.forEach((th, i) => {
    if (th.dataset.cidx === undefined || th.dataset.cidx === '') th.dataset.cidx = String(i);
  });
  const nCol = heads.length;

  const rows = Array.prototype.slice.call(table.tBodies[0].rows);
  rows.forEach(tr => {
    const cells = gridCells(tr);
    if (cells.length !== nCol) { tr.dataset.gridRagged = '1'; return; }
    delete tr.dataset.gridRagged;
    cells.forEach((td, i) => {
      if (td.dataset.cidx === undefined || td.dataset.cidx === '') td.dataset.cidx = String(i);
    });
    if (def.rowAttr && tr.getAttribute(def.rowAttr) !== null &&
        !tr.querySelector('[data-grid-sel]')) {
      const td = document.createElement('td');
      td.className = 'grid-c1';
      td.innerHTML = '<input type="checkbox" data-grid-sel="' +
        esc(tr.getAttribute(def.rowAttr)) + '" aria-label="选择该行">';
      tr.insertBefore(td, tr.firstChild);
    }
  });

  // 3) 列顺序
  if (cfg.perm && cfg.perm.length === nCol) {
    const pos = {};
    cfg.perm.forEach((src, p) => { pos[src] = p; });
    const reorder = (tr, cells) => {
      if (cells.length !== nCol) return;
      const sorted = cells.slice().sort((a, b) =>
        (pos[+a.dataset.cidx] === undefined ? 99 : pos[+a.dataset.cidx]) -
        (pos[+b.dataset.cidx] === undefined ? 99 : pos[+b.dataset.cidx]));
      const frag = document.createDocumentFragment();
      sorted.forEach(c => frag.appendChild(c));
      const first = tr.firstElementChild;
      if (first && first.classList.contains('grid-c1')) tr.insertBefore(frag, tr.children[1] || null);
      else tr.appendChild(frag);
    };
    reorder(headRow, heads);
    rows.forEach(tr => { if (!tr.dataset.gridRagged) reorder(tr, gridCells(tr)); });
  }

  // 4) 显示 / 隐藏
  const hideSet = new Set((cfg.hide || []).map(Number));
  Array.prototype.forEach.call(table.querySelectorAll('[data-cidx]'), c => {
    c.classList.toggle('grid-hidden', hideSet.has(+c.dataset.cidx));
  });

  // 5) 固定列：勾选列 + 第一个可见数据列
  const visibleHeads = Array.prototype.filter.call(headRow.children,
    th => !th.hasAttribute('data-grid-selcol') && !th.classList.contains('grid-hidden'));
  const stick = visibleHeads.length ? visibleHeads[0].dataset.cidx : null;
  const hasSelCol = !!headRow.querySelector('[data-grid-selcol]');
  [headRow].concat(rows).forEach(tr => {
    Array.prototype.forEach.call(tr.children, c => {
      const isSel = c.hasAttribute('data-grid-selcol');
      const on = isSel || (stick !== null && c.dataset.cidx === stick);
      c.classList.toggle('grid-s1', on);
      // 两列都要贴左边：勾选列 0，数据列 34
      if (on) c.style.left = (hasSelCol && !isSel) ? '34px' : '0px';
      else c.style.left = '';
    });
  });
  table.classList.add('grid-sticky');

  // 6) 行高
  table.classList.remove('is-compact', 'is-cozy');
  if (cfg.dense === 'compact') table.classList.add('is-compact');
  else if (cfg.dense === 'cozy') table.classList.add('is-cozy');

  // 7) 勾选还原
  gridSyncColBoxes(table.id);
  const selSet = new Set(gridSelSet(def.key).map(String));
  const boxes = table.querySelectorAll('[data-grid-sel]');
  let allOn = boxes.length > 0, someOn = false;
  Array.prototype.forEach.call(boxes, b => {
    const on = selSet.has(String(b.dataset.gridSel));
    b.checked = on;
    if (on) someOn = true; else allOn = false;
    const tr = b.closest('tr');
    if (tr) tr.classList.toggle('grid-on', on);
  });
  const allBox = table.querySelector('[data-grid-all]');
  if (allBox) {
    allBox.checked = allOn;
    allBox.indeterminate = someOn && !allOn;
  }
  gridBulkBar();
}

/* ---------------- 工具条 ---------------- */
function gridBar(table, def) {
  const tid = table.id;
  if (!table.tHead || !table.tHead.rows[0] || !table.tBodies[0]) return;
  const cfg = gridCfg(def.key);
  const headRow = table.tHead.rows[0];
  const heads = Array.prototype.filter.call(headRow.children,
    th => !th.hasAttribute('data-grid-selcol'));
  let bar = document.querySelector('[data-grid-bar="' + tid + '"]');
  // 只有列数变了才重建（表格换了结构）。顺序变化不能重建——
  // 重建会把整个 <details> 换成新的，用户刚点开��列设置浮层会被关掉。
  if (bar && bar.getAttribute('data-ncol') !== String(heads.length)) {
    bar.remove();
    bar = null;
  }
  if (!bar) {
    bar = document.createElement('div');
    bar.className = 'grid-bar';
    bar.setAttribute('data-grid-bar', tid);
    bar.innerHTML =
      '<span class="grid-count" data-grid-count></span>' +
      '<div class="grid-dens" role="group" aria-label="行高">' +
        [['compact', '紧凑'], ['normal', '标准'], ['cozy', '宽松']].map(x =>
          '<button type="button" data-grid-dense="' + x[0] + '"' +
          (cfg.dense === x[0] ? ' class="on" aria-pressed="true"' : ' aria-pressed="false"') +
          '>' + x[1] + '</button>').join('') +
      '</div>' +
      '<details class="grid-pop">' +
        '<summary>列设置</summary>' +
        '<div class="grid-pop-body">' +
          '<div class="grid-pop-tip">勾选要显示的列；↑↓ 调顺序。设置按表格自动记住。</div>' +
          '<div class="grid-cols" data-grid-cols="' + tid + '">' +
            heads.map(th => {
              const i = +th.dataset.cidx;
              const label = (th.textContent || '').trim() || ('列 ' + (i + 1));
              const on = (cfg.hide || []).indexOf(i) < 0;
              return '<div class="grid-col">' +
                '<label><input type="checkbox" data-grid-col="' + tid + '" data-i="' + i + '"' +
                (on ? ' checked' : '') + '> ' + esc(cut(label, 18)) + '</label>' +
                '<span class="grid-col-mv">' +
                  '<button type="button" data-grid-mv="' + tid + '" data-i="' + i +
                    '" data-d="-1" aria-label="' + esc(label) + ' 上移">↑</button>' +
                  '<button type="button" data-grid-mv="' + tid + '" data-i="' + i +
                    '" data-d="1" aria-label="' + esc(label) + ' 下移">↓</button>' +
                '</span></div>';
            }).join('') +
          '</div>' +
          '<div class="grid-pop-foot">' +
            '<button type="button" class="btn btn-sm" data-grid-reset="' + tid + '">恢复默认</button>' +
            '<button type="button" class="btn btn-sm" data-grid-allcol="' + tid + '">全部显示</button>' +
          '</div>' +
        '</div>' +
      '</details>';
    const anchor = table.closest('.table-wrap') || table;
    anchor.parentNode.insertBefore(bar, anchor);
    bar.setAttribute('data-ncol', String(heads.length));
  }
  const cnt = bar.querySelector('[data-grid-count]');
  if (cnt) {
    const n = table.tBodies[0].rows.length;
    cnt.textContent = n ? n + ' 行' : '';
  }
  gridSyncColBoxes(tid);
  gridSyncColOrder(tid);
}

/* 清单顺序跟随表头实际顺序（就地移动节点，浮层保持打开） */
function gridSyncColOrder(tid) {
  const table = gridTable(tid);
  const wrap = document.querySelector('[data-grid-cols="' + tid + '"]');
  if (!table || !table.tHead || !wrap) return;
  const order = Array.prototype.filter.call(table.tHead.rows[0].children,
    th => !th.hasAttribute('data-grid-selcol')).map(th => th.dataset.cidx);
  const items = {};
  Array.prototype.forEach.call(wrap.children, el => {
    const box = el.querySelector('[data-grid-col]');
    if (box) items[box.dataset.i] = el;
  });
  const cur = Array.prototype.map.call(wrap.children, el => {
    const box = el.querySelector('[data-grid-col]');
    return box ? box.dataset.i : '';
  }).join(',');
  if (cur === order.join(',')) return;
  const frag = document.createDocumentFragment();
  order.forEach(i => { if (items[i]) frag.appendChild(items[i]); });
  wrap.appendChild(frag);
}

/* 让「列设置」里的复选框始终反映真实隐藏状态。
   以前只在创建时写一次 checked，恢复默认/全部显示后界面就和实际脱节了。
   顺带把「最后一列」置灰，避免点了才被 toast 拦下。 */
function gridSyncColBoxes(tid) {
  const def = GRID_DEFS[tid];
  if (!def) return;
  const cfg = gridCfg(def.key);
  const hide = new Set((cfg.hide || []).map(Number));
  const boxes = document.querySelectorAll('[data-grid-col="' + tid + '"]');
  let visible = 0;
  Array.prototype.forEach.call(boxes, b => { if (!hide.has(+b.dataset.i)) visible++; });
  Array.prototype.forEach.call(boxes, b => {
    const on = !hide.has(+b.dataset.i);
    if (b.checked !== on) b.checked = on;
    const last = on && visible <= 1;
    b.disabled = last;
    const row = b.closest('.grid-col');
    if (row) row.classList.toggle('is-last', last);
  });
}

/* ---------------- 键盘 ---------------- */
function gridBindKeys(table, def) {
  if (table.dataset.gridKeys === '1') return;
  const tbody = table.tBodies[0];
  if (!tbody) return;
  table.dataset.gridKeys = '1';
  tbody.tabIndex = 0;
  tbody.addEventListener('focus', e => {
    if (e.target !== tbody) return;
    if (!table.querySelector('tr.grid-focus')) gridFocus(table, def, 0);
  });
  table.addEventListener('keydown', e => {
    if (!def.rowAttr) return;
    const rows = gridDataRows(table, def);
    if (!rows.length) return;
    const cur = table.querySelector('tr.grid-focus');
    const i = cur ? rows.indexOf(cur) : -1;
    if (e.key === 'ArrowDown') {
      e.preventDefault(); gridFocus(table, def, Math.min(rows.length - 1, i + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault(); gridFocus(table, def, Math.max(0, i <= 0 ? 0 : i - 1));
    } else if (e.key === 'Home') {
      e.preventDefault(); gridFocus(table, def, 0);
    } else if (e.key === 'End') {
      e.preventDefault(); gridFocus(table, def, rows.length - 1);
    } else if (e.key === 'Enter' && cur) {
      e.preventDefault();
      const btn = cur.querySelector('[data-payopen],[data-reply],[data-docedit]');
      if (btn) btn.click(); else cur.click();
    } else if (e.key === 'Enter' && !cur) {
      e.preventDefault(); gridFocus(table, def, 0);
    } else if (e.key === ' ' && cur) {
      const box = cur.querySelector('[data-grid-sel]');
      if (box) { e.preventDefault(); box.checked = !box.checked; gridToggle(def, box); }
    } else if (e.key === 'Escape') {
      gridClearSel(def.key);
    }
  });
}

function gridFocus(table, def, i) {
  const rows = gridDataRows(table, def);
  const tr = rows[i];
  if (!tr) return;
  Array.prototype.forEach.call(table.querySelectorAll('tr.grid-focus'),
    x => x.classList.remove('grid-focus'));
  tr.classList.add('grid-focus');
  const box = tr.querySelector('[data-grid-sel]');
  try { (box || table.tBodies[0]).focus({ preventScroll: true }); } catch (e) {}
  if (tr.scrollIntoView) {
    try { tr.scrollIntoView({ block: 'nearest' }); } catch (e) {}
  }
}

/* ---------------- 选择 / 批量条 ---------------- */
function gridToggle(def, box) {
  const id = String(box.dataset.gridSel);
  const arr = gridSelSet(def.key);
  const pos = arr.indexOf(id);
  if (box.checked && pos < 0) arr.push(id);
  if (!box.checked && pos >= 0) arr.splice(pos, 1);
  const tr = box.closest('tr');
  if (tr) tr.classList.toggle('grid-on', box.checked);
  gridBulkBar();
}

function gridClearSel(key) {
  S.grid.sel[key] = [];
  Object.keys(GRID_DEFS).forEach(tid => {
    const t = gridTable(tid);
    if (t && GRID_DEFS[tid].key === key) gridApply(t, GRID_DEFS[tid]);
  });
  gridBulkBar();
}

function gridBulkBar() {
  const cand = Object.keys(GRID_DEFS)
    .map(tid => ({ tid, def: GRID_DEFS[tid], table: gridTable(tid) }))
    .filter(x => x.table && x.def.bulk && x.def.key && gridVisibleView(x.table) &&
      gridSelSet(x.def.key).length > 0);
  let bar = document.getElementById('gridBulk');
  if (!cand.length) { if (bar) bar.remove(); return; }
  const cur = cand[0];
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'gridBulk';
    bar.className = 'grid-bulk';
    document.body.appendChild(bar);
  }
  bar.dataset.gridTid = cur.tid;
  bar.innerHTML = '<span class="gb-n">已选 <b>' + gridSelSet(cur.def.key).length +
    '</b> 行 <span class="gb-t">' + esc(cur.def.title) + '</span></span>' +
    cur.def.bulk.map((a, i) => {
      if (a.t === 'select') {
        return '<select class="select" data-grid-bulk-sel="' + i + '" aria-label="' +
          esc(a.label) + '"><option value="">' + esc(a.label) + '…</option>' +
          a.opts.map(o => '<option value="' + esc(o[0]) + '">' + esc(o[1]) + '</option>').join('') +
          '</select>';
      }
      return '<button type="button" class="btn btn-sm" data-grid-bulk-act="' + i + '">' +
        esc(a.label) + '</button>';
    }).join('') +
    '<button type="button" class="btn btn-sm gb-x" data-grid-bulk-clear="1">清除</button>';
}

async function gridRunBulk(tid, actionIdx, value) {
  const def = GRID_DEFS[tid];
  if (!def) return;
  const action = (def.bulk || [])[actionIdx];
  if (!action) return;
  if (action.t === 'export') return gridExport(tid, def);
  const ids = gridSelSet(def.key).slice();
  if (!ids.length) return toast('请先勾选记录', true);

  let body = {};
  if (action.t === 'select') {
    if (!value) return;
    body[action.field] = value;
  } else {
    body = Object.assign({}, action.body || {});
  }

  const bar = document.getElementById('gridBulk');
  if (bar) bar.classList.add('busy');
  let ok = 0, fail = 0;
  for (const id of ids) {
    try {
      const r = await api(action.api, Object.assign({ id: +id }, body));
      if (r && r.ok === false) fail++; else ok++;
    } catch (e) { fail++; }
  }
  if (bar) bar.classList.remove('busy');
  S.grid.sel[def.key] = [];
  const verb = action.t === 'select' ? '修改' : action.label;
  toast(verb + '完成：成功 ' + ok + ' 条' + (fail ? '，失败 ' + fail + ' 条' : ''), fail > 0);
  await loadView(S.view);
}

function gridExport(tid, def) {
  const table = gridTable(tid);
  const ids = new Set(gridSelSet(def.key).map(String));
  const headRow = table.tHead.rows[0];
  const heads = Array.prototype.filter.call(headRow.children,
    th => !th.hasAttribute('data-grid-selcol') && !th.classList.contains('grid-hidden'));
  const out = [heads.map(th => (th.textContent || '').trim()).join(',')];
  gridDataRows(table, def).forEach(tr => {
    if (!ids.has(String(tr.getAttribute(def.rowAttr)))) return;
    const cells = Array.prototype.filter.call(tr.children,
      td => !td.classList.contains('grid-c1') && !td.classList.contains('grid-hidden'));
    out.push(cells.map((td, i) => {
      const head = (heads[i] ? heads[i].textContent : '').trim();
      if (/^操作$/.test(head)) return '""';
      const s = (td.innerText || td.textContent || '').replace(/\s+/g, ' ').trim();
      return '"' + s.replace(/"/g, '""') + '"';
    }).join(','));
  });
  const blob = new Blob(['\ufeff' + out.join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = (def.title || '表格') + '-' + ids.size + '行-' +
    new Date().toISOString().slice(0, 10) + '.csv';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1200);
  toast('已导出 ' + ids.size + ' 行');
}

/* ---------------- 全局委托 ---------------- */
(function gridInit() {
  document.addEventListener('change', e => {
    const t = e.target;

    const all = t.closest && t.closest('[data-grid-all]');
    if (all) {
      const table = all.closest('table');
      const def = gridDefOf(table);
      if (!def) return;
      const arr = [];
      Array.prototype.forEach.call(table.querySelectorAll('[data-grid-sel]'), b => {
        b.checked = all.checked;
        if (all.checked) arr.push(String(b.dataset.gridSel));
        const tr = b.closest('tr');
        if (tr) tr.classList.toggle('grid-on', all.checked);
      });
      S.grid.sel[def.key] = arr;
      gridBulkBar();
      return;
    }

    const box = t.closest && t.closest('[data-grid-sel]');
    if (box) {
      const table = box.closest('table');
      const def = gridDefOf(table);
      if (!def) return;
      gridToggle(def, box);
      const allBox = table.querySelector('[data-grid-all]');
      const boxes = table.querySelectorAll('[data-grid-sel]');
      const n = Array.prototype.filter.call(boxes, b => b.checked).length;
      if (allBox) {
        allBox.checked = n === boxes.length && n > 0;
        allBox.indeterminate = n > 0 && n < boxes.length;
      }
      return;
    }

    const bsel = t.closest && t.closest('[data-grid-bulk-sel]');
    if (bsel && bsel.value) {
      const bar = bsel.closest('#gridBulk');
      gridRunBulk(bar.dataset.gridTid, +bsel.dataset.gridBulkSel, bsel.value);
      return;
    }

    const col = t.closest && t.closest('[data-grid-col]');
    if (col) {
      const tid = col.dataset.gridCol;
      const def = GRID_DEFS[tid];
      const table = gridTable(tid);
      if (!def || !table) return;
      const cfg = gridCfg(def.key);
      const i = +col.dataset.i;
      const hide = new Set((cfg.hide || []).map(Number));
      if (col.checked) hide.delete(i); else hide.add(i);
      const total = table.tHead.rows[0].children.length -
        (table.tHead.rows[0].querySelector('[data-grid-selcol]') ? 1 : 0);
      if (hide.size >= total) {
        hide.delete(i); col.checked = true;
        toast('至少要保留一列', true);
      }
      cfg.hide = Array.from(hide);
      gridPersist();
      gridApply(table, def);
      gridSyncColBoxes(tid);
      return;
    }
  });

  document.addEventListener('click', e => {
    const t = e.target;

    const dens = t.closest && t.closest('[data-grid-dense]');
    if (dens) {
      const bar = dens.closest('[data-grid-bar]');
      const tid = bar && bar.dataset.gridBar;
      const def = GRID_DEFS[tid];
      const table = gridTable(tid);
      if (!def || !table) return;
      const cfg = gridCfg(def.key);
      cfg.dense = dens.dataset.gridDense;
      gridPersist();
      Array.prototype.forEach.call(bar.querySelectorAll('[data-grid-dense]'), b => {
        const on = b === dens;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      gridApply(table, def);
      return;
    }

    const mv = t.closest && t.closest('[data-grid-mv]');
    if (mv) {
      const tid = mv.dataset.gridMv;
      const def = GRID_DEFS[tid];
      const table = gridTable(tid);
      if (!def || !table) return;
      const headRow = table.tHead.rows[0];
      const nCol = headRow.children.length -
        (headRow.querySelector('[data-grid-selcol]') ? 1 : 0);
      const cfg = gridCfg(def.key);
      const perm = (cfg.perm && cfg.perm.length === nCol)
        ? cfg.perm.slice() : Array.from({ length: nCol }, (_, i) => i);
      const i = +mv.dataset.i, d = +mv.dataset.d;
      const p = perm.indexOf(i), q = p + d;
      if (p < 0 || q < 0 || q >= perm.length) return;
      perm[p] = perm[q]; perm[q] = i;
      cfg.perm = perm;
      gridPersist();
      gridApply(table, def);
      gridSyncColOrder(tid);
      return;
    }

    const reset = t.closest && t.closest('[data-grid-reset]');
    if (reset) {
      const tid = reset.dataset.gridReset;
      const def = GRID_DEFS[tid];
      const table = gridTable(tid);
      if (!def || !table) return;
      gridStore()[def.key] = { hide: [], perm: null, dense: 'compact' };
      gridPersist();
      const bar = document.querySelector('[data-grid-bar="' + tid + '"]');
      if (bar) Array.prototype.forEach.call(bar.querySelectorAll('[data-grid-dense]'), b => {
        const on = b.dataset.gridDense === 'compact';
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      gridSyncColBoxes(tid);
      gridApply(table, def);
      toast('已恢复默认列设置');
      return;
    }

    const allCol = t.closest && t.closest('[data-grid-allcol]');
    if (allCol) {
      const tid = allCol.dataset.gridAllcol;
      const def = GRID_DEFS[tid];
      const table = gridTable(tid);
      if (!def || !table) return;
      gridCfg(def.key).hide = [];
      gridPersist();
      gridSyncColBoxes(tid);
      gridApply(table, def);
      return;
    }

    const bact = t.closest && t.closest('[data-grid-bulk-act]');
    if (bact) {
      const bar = bact.closest('#gridBulk');
      gridRunBulk(bar.dataset.gridTid, +bact.dataset.gridBulkAct);
      return;
    }

    if (t.closest && t.closest('[data-grid-bulk-clear]')) {
      Object.keys(GRID_DEFS).forEach(tid => {
        const def = GRID_DEFS[tid];
        const tb = gridTable(tid);
        if (tb && def.key) {
          S.grid.sel[def.key] = [];
          gridApply(tb, def);
        }
      });
      gridBulkBar();
      return;
    }

    const tr = t.closest && t.closest('tbody tr');
    if (tr) {
      const table = tr.closest('table');
      const def = gridDefOf(table);
      if (def && def.rowAttr && tr.getAttribute(def.rowAttr) !== null) {
        Array.prototype.forEach.call(table.querySelectorAll('tr.grid-focus'),
          x => x.classList.remove('grid-focus'));
        tr.classList.add('grid-focus');
      }
    }

    if (!t.closest || !t.closest('.grid-pop')) {
      document.querySelectorAll('.grid-pop[open]').forEach(d => d.removeAttribute('open'));
    }
  });

  const watch = () => {
    Object.keys(GRID_DEFS).forEach(tid => {
      const t = gridTable(tid);
      if (!t || t.dataset.gridObs === '1') return;
      t.dataset.gridObs = '1';
      // 必须监听整张表：各渲染函数都是 table.innerHTML = ...
      // 会把 <tbody> 整个换掉，挂在旧 tbody 上的 observer 会失效
      const mo = new MutationObserver(() => {
        if (t.dataset.gridBusy === '1') return;
        gridEnhance(tid);
      });
      mo.observe(t, { childList: true, subtree: true });
    });
  };

  watch();
  const prevGo = window.go;
  if (typeof prevGo === 'function') {
    window.go = function () {
      const r = prevGo.apply(this, arguments);
      setTimeout(() => { watch(); }, 300);
      return r;
    };
  }
  setTimeout(() => { watch(); Object.keys(GRID_DEFS).forEach(gridEnhance); }, 500);
})();

/* ============================================================
   M6 · 全局命令面板 + 待办提醒（2026-11-15）
   Ctrl/⌘+K：一个入口直达「导航 / 命令 / 邮件 / 客户 / 待办 / 附件 / 项目」
   铃铛：逾期与今日待办常驻可见，点条目直接打开对应待办
   约束：只调既有接口与既有按钮（btnAddTodo 等），不改业务逻辑
   ============================================================ */

S.cmdk = S.cmdk || { open: false, items: [], idx: 0, q: '', seq: 0, timer: 0 };

const m6Today = () => {
  const d = new Date();
  const p = n => (n < 10 ? '0' + n : '' + n);
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
};
S.bell = S.bell || { items: [], overdue: 0, today: 0, ts: 0, loaded: false };

const CMDK_RECENT_KEY = 'crm.cmdk.recent';

/* ---------------- 动作表：全部复用页面里已有的按钮 ---------------- */
const CMDK_ACTIONS = [
  { id: 'act-new-todo', label: '新建待办', hint: '标题 / 到期日 / 优先级', btn: 'btnAddTodo' },
  { id: 'act-new-cust', label: '新建客户', hint: '手工建档', btn: 'btnAddCustomer' },
  { id: 'act-new-proj', label: '新建项目', hint: '知识树根节点', btn: 'btnNewProject' },
  { id: 'act-upload', label: '上传文档', hint: '合同 / 凭证 / 对账单', btn: 'topUpload' },
  { id: 'act-sync', label: '同步邮箱', hint: 'IMAP + 本地缓存', btn: 'topSync' },
  { id: 'act-refresh', label: '刷新数据', hint: '重新拉取当前视图', btn: 'topRefresh' },
  { id: 'act-daily', label: '今日待办整理', hint: '扫描需回复邮件并生成待办', btn: 'btnDailyRun' },
  { id: 'act-digest', label: '生成每日摘要', hint: '汇总今天该处理的事', btn: 'btnDigestRun' },
  { id: 'act-export-cust', label: '导出客户 Excel', hint: '含级别、阶段、跟进', btn: 'btnExport' },
  { id: 'act-new-tab', label: '新建标签页', hint: '并行处理另一个对象', btn: 'tabNew' }
];

const cmdkClick = id => {
  const el = document.getElementById(id);
  if (el) el.click();
  return !!el;
};

function cmdkNavList() {
  const order = Array.prototype.map.call(
    document.querySelectorAll('.nav-item[data-view]'), b => b.dataset.view);
  const seen = {};
  return order.filter(v => (seen[v] ? false : (seen[v] = 1))).map(v => ({
    id: 'nav-' + v, kind: 'nav', label: (TITLES[v] || [v])[0] || v,
    hint: (TITLES[v] || ['', ''])[1] || '', run: () => go(v)
  }));
}

function cmdkActionList() {
  return CMDK_ACTIONS.map(a => ({
    id: a.id, kind: 'act', label: a.label, hint: a.hint,
    run: () => { if (!cmdkClick(a.btn)) toast('这个入口不在当前页面，已跳过', true); }
  }));
}

/* ---------------- 模糊匹配 ---------------- */
function cmdkScore(text, q) {
  if (!q) return 1;
  const t = String(text || '').toLowerCase();
  const s = String(q).toLowerCase();
  if (!t) return 0;
  if (t === s) return 120;
  if (t.indexOf(s) === 0) return 100;
  const at = t.indexOf(s);
  if (at > 0) return Math.max(20, 85 - at);
  let ti = 0, gap = 0, last = -1;
  for (const ch of s) {
    const p = t.indexOf(ch, ti);
    if (p < 0) return 0;
    if (last >= 0) gap += p - last - 1;
    last = p; ti = p + 1;
  }
  return Math.max(6, 45 - gap);
}

/* ---------------- 面板 DOM ---------------- */
function cmdkBuild() {
  if (document.getElementById('cmdk')) return;
  const d = document.createElement('div');
  d.id = 'cmdk';
  d.className = 'cmdk';
  d.hidden = true;
  d.innerHTML =
    '<div class="cmdk-mask" data-cmdk-close="1"></div>' +
    '<div class="cmdk-panel" role="dialog" aria-modal="true" aria-label="全局命令面板">' +
      '<div class="cmdk-search">' +
        '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" ' +
        'stroke-width="1.8" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle>' +
        '<path d="m20 20-3.5-3.5"></path></svg>' +
        '<input id="cmdkInput" class="cmdk-input" type="text" role="combobox" ' +
        'aria-expanded="true" aria-controls="cmdkList" aria-autocomplete="list" ' +
        'placeholder="搜客户 / 邮件 / 待办 / 项目，或输入命令…" autocomplete="off" spellcheck="false">' +
        '<kbd class="cmdk-esc">Esc</kbd>' +
      '</div>' +
      '<div class="cmdk-list" id="cmdkList" role="listbox" aria-label="结果"></div>' +
      '<div class="cmdk-foot">' +
        '<span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>' +
        '<span><kbd>Enter</kbd> 打开</span>' +
        '<span class="cmdk-stat" id="cmdkStat"></span>' +
      '</div>' +
    '</div>';
  document.body.appendChild(d);
}

function cmdkOpen(prefill) {
  cmdkBuild();
  const wrap = document.getElementById('cmdk');
  if (S.cmdk.open) { cmdkFocusInput(); return; }
  S.cmdk.open = true;
  const ae = document.activeElement;
  S.cmdk.prevFocus = (ae && ae !== document.body) ? ae : null;
  S.cmdk.q = prefill || '';
  S.cmdk.idx = 0;
  wrap.hidden = false;
  document.body.classList.add('cmdk-on');
  const input = document.getElementById('cmdkInput');
  input.value = S.cmdk.q;
  cmdkRender();
  cmdkFocusInput();
  if (S.cmdk.q) cmdkRemote(S.cmdk.q);
}

function cmdkFocusInput() {
  const input = document.getElementById('cmdkInput');
  if (input) { input.focus(); input.select(); }
}

function cmdkClose() {
  const wrap = document.getElementById('cmdk');
  if (!wrap || !S.cmdk.open) return;
  S.cmdk.open = false;
  wrap.hidden = true;
  document.body.classList.remove('cmdk-on');
  S.cmdk.q = '';
  S.cmdk.items = [];
  const input = document.getElementById('cmdkInput');
  if (input) input.blur();
  const back = S.cmdk.prevFocus;
  S.cmdk.prevFocus = null;
  if (back && document.contains(back)) {
    try { back.focus({ preventScroll: true }); } catch (e) {}
  }
}

/* ---------------- 渲染 ---------------- */
function cmdkRecentIds() {
  try { return JSON.parse(localStorage.getItem(CMDK_RECENT_KEY) || '[]') || []; }
  catch (e) { return []; }
}

function cmdkPushRecent(id) {
  try {
    const arr = cmdkRecentIds().filter(x => x !== id);
    arr.unshift(id);
    localStorage.setItem(CMDK_RECENT_KEY, JSON.stringify(arr.slice(0, 8)));
  } catch (e) {}
}

const CMDK_GROUP_LABEL = {
  recent: '最近使用', act: '操作', nav: '跳转',
  mail: '邮件', customer: '客户', todo: '待办', attachment: '附件', project: '项目'
};

function cmdkAllLocal(q) {
  const acts = cmdkActionList();
  const navs = cmdkNavList();
  if (!q) {
    const recent = cmdkRecentIds();
    const pool = acts.concat(navs);
    const items = recent.map(id => pool.find(x => x.id === id)).filter(Boolean)
      .map(x => Object.assign({}, x, { group: 'recent' }));
    return items.concat(
      acts.map(x => Object.assign({}, x, { group: 'act' })),
      navs.map(x => Object.assign({}, x, { group: 'nav' }))
    );
  }
  const pick = arr => {
    const scored = [];
    arr.forEach(x => {
      const sc = Math.max(cmdkScore(x.label, q), cmdkScore(x.hint, q) * 0.6);
      if (sc > 0) scored.push(Object.assign({}, x, { group: x.kind, score: sc }));
    });
    scored.sort((a, b) => b.score - a.score);
    return scored;
  };
  // 分块返回：先操作后跳转，块内按相关度——避免同一分组被排序拆成好几段
  return pick(acts).slice(0, 5).concat(pick(navs).slice(0, 5));
}

function cmdkRender(remote) {
  const list = document.getElementById('cmdkList');
  const stat = document.getElementById('cmdkStat');
  if (!list) return;
  const q = S.cmdk.q.trim();
  const local = cmdkAllLocal(q);
  const items = local.concat(remote || []);
  S.cmdk.items = items;
  if (S.cmdk.idx >= items.length) S.cmdk.idx = Math.max(0, items.length - 1);

  if (!items.length) {
    list.innerHTML = '<div class="cmdk-empty">没有匹配。<div class="cmdk-empty-hint">' +
      '试试客户简称、邮件主题关键词、PO 号，或输入「新建 / 同步 / 导出」这类动词。</div></div>';
    if (stat) stat.textContent = '';
    return;
  }

  let html = '', lastGroup = '';
  items.forEach((it, i) => {
    if (it.group !== lastGroup) {
      html += '<div class="cmdk-g" role="presentation">' + esc(CMDK_GROUP_LABEL[it.group] || '') + '</div>';
      lastGroup = it.group;
    }
    html += '<div class="cmdk-item' + (i === S.cmdk.idx ? ' on' : '') + '" role="option" ' +
      'id="cmdk-i' + i + '" aria-selected="' + (i === S.cmdk.idx ? 'true' : 'false') + '" ' +
      'data-cmdk-i="' + i + '">' +
      '<span class="ci-label">' + cmdkHighlight(it.label, q) + '</span>' +
      (it.hint ? '<span class="ci-hint">' + esc(cut(it.hint, 46)) + '</span>' : '') +
      '<span class="ci-kind">' + esc(CMDK_GROUP_LABEL[it.group] || '') + '</span>' +
      '</div>';
  });
  list.innerHTML = html;
  if (stat) stat.textContent = items.length + ' 项';
  const input = document.getElementById('cmdkInput');
  if (input && items[S.cmdk.idx]) input.setAttribute('aria-activedescendant', 'cmdk-i' + S.cmdk.idx);
  const cur = list.querySelector('.cmdk-item.on');
  if (cur && cur.scrollIntoView) {
    try { cur.scrollIntoView({ block: 'nearest' }); } catch (e) {}
  }
}

function cmdkHighlight(text, q) {
  const t = String(text || '');
  if (!q) return esc(t);
  const at = t.toLowerCase().indexOf(q.toLowerCase());
  if (at < 0) return esc(t);
  return esc(t.slice(0, at)) + '<mark>' + esc(t.slice(at, at + q.length)) + '</mark>' +
    esc(t.slice(at + q.length));
}

/* ---------------- 远端检索（复用 /api/search） ---------------- */
function cmdkRemote(q) {
  clearTimeout(S.cmdk.timer);
  S.cmdk.timer = setTimeout(async () => {
    if (!q || !S.cmdk.open) return;
    const seq = ++S.cmdk.seq;
    try {
      const d = await api('/api/search?q=' + encodeURIComponent(q));
      if (seq !== S.cmdk.seq || !S.cmdk.open) return;
      const out = [];
      (d.groups || []).forEach(g => {
        (g.items || []).forEach(it => {
          out.push({
            id: g.kind + '-' + it.id, group: g.kind, label: it.title || ('#' + it.id),
            hint: [it.sub, it.extra].filter(Boolean).join(' · '),
            run: () => cmdkOpenRecord(g.kind, it)
          });
        });
      });
      cmdkRender(out);
    } catch (e) {
      cmdkRender([]);
    }
  }, 180);
}

function cmdkOpenRecord(kind, it) {
  const id = it.id;
  if (kind === 'mail') { go('inquiries'); setTimeout(() => { try { openInquiry(id); } catch (e) {} }, 220); }
  else if (kind === 'customer') { go('customers'); setTimeout(() => { try { openCustomer(id); } catch (e) {} }, 220); }
  else if (kind === 'todo') { go('todos'); setTimeout(() => { try { openTodo(id); } catch (e) {} }, 220); }
  else if (kind === 'project') { go('knowledge'); }
  else if (kind === 'attachment') { window.open('/api/file/' + id + '?kind=attachment', '_blank'); }
}

function cmdkRun(i) {
  const it = S.cmdk.items[i];
  if (!it) return;
  cmdkPushRecent(it.id);
  cmdkClose();
  try { it.run(); } catch (e) { toast('命令执行失败：' + (e.message || e), true); }
}

function cmdkMove(d) {
  const n = S.cmdk.items.length;
  if (!n) return;
  S.cmdk.idx = (S.cmdk.idx + d + n) % n;
  cmdkRender();
}

/* ---------------- 待办提醒 ---------------- */
function bellBuild() {
  if (document.getElementById('bellBtn')) return;
  const host = document.querySelector('.top-actions');
  if (!host) return;
  const wrap = document.createElement('div');
  wrap.className = 'bell';
  wrap.innerHTML =
    '<button type="button" class="bell-btn" id="bellBtn" aria-haspopup="true" ' +
    'aria-expanded="false" aria-label="待办提醒">' +
      '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" ' +
      'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"></path>' +
      '<path d="M13.7 21a2 2 0 0 1-3.4 0"></path></svg>' +
      '<span class="bell-badge" id="bellBadge" hidden></span>' +
    '</button>' +
    '<div class="bell-pop" id="bellPop" hidden>' +
      '<div class="bell-head"><b>待办提醒</b><span class="hint" id="bellMeta"></span></div>' +
      '<div class="bell-list" id="bellList"></div>' +
      '<div class="bell-foot"><button type="button" class="btn btn-sm" id="bellAll">查看全部待办</button>' +
      '<button type="button" class="btn btn-sm" id="bellCmd">命令面板 ⌘K</button></div>' +
    '</div>';
  const anchorEl = document.getElementById('topRefresh');
  const anchor = (anchorEl && anchorEl.parentNode === host) ? anchorEl : host.firstChild;
  host.insertBefore(wrap, anchor);

  const btn = document.getElementById('bellBtn');
  btn.onclick = e => {
    e.stopPropagation();
    const pop = document.getElementById('bellPop');
    const open = pop.hidden;
    pop.hidden = !open;
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.classList.toggle('on', open);
    if (open) loadBell(true);
  };
  document.getElementById('bellAll').onclick = () => {
    document.getElementById('bellPop').hidden = true;
    document.getElementById('bellBtn').setAttribute('aria-expanded', 'false');
    go('todos');
  };
  document.getElementById('bellCmd').onclick = () => {
    document.getElementById('bellPop').hidden = true;
    cmdkOpen();
  };
  document.getElementById('bellList').addEventListener('click', e => {
    const row = e.target.closest('[data-bell-todo]');
    if (!row) return;
    document.getElementById('bellPop').hidden = true;
    document.getElementById('bellBtn').setAttribute('aria-expanded', 'false');
    const id = +row.dataset.bellTodo;
    go('todos');
    setTimeout(() => { try { openTodo(id); } catch (err) {} }, 240);
  });

  document.addEventListener('click', e => {
    if (!e.target.closest || e.target.closest('.bell')) return;
    const pop = document.getElementById('bellPop');
    if (pop && !pop.hidden) {
      pop.hidden = true;
      document.getElementById('bellBtn').setAttribute('aria-expanded', 'false');
      document.getElementById('bellBtn').classList.remove('on');
    }
  });
}

async function loadBell(force) {
  if (!document.getElementById('bellBadge')) return;
  const now = Date.now();
  if (!force && S.bell.loaded && now - S.bell.ts < 60000) return bellPaint();
  try {
    const [d, st] = await Promise.all([
      api('/api/todos?status=open'),
      api('/api/todo/stats')
    ]);
    const today = m6Today();
    const items = (d.items || []).slice().sort((a, b) =>
      String(a.due_date || '9999').localeCompare(String(b.due_date || '9999')));
    S.bell.items = items;
    S.bell.overdue = +((st || {}).overdue || 0);
    S.bell.today = items.filter(x => (x.due_date || '') === today).length;
    S.bell.ts = now;
    S.bell.loaded = true;
    bellPaint();
  } catch (e) { /* 提醒失败不能影响主流程 */ }
}

function bellPaint() {
  const badge = document.getElementById('bellBadge');
  const list = document.getElementById('bellList');
  const meta = document.getElementById('bellMeta');
  if (!badge || !list) return;
  const n = S.bell.overdue + S.bell.today;
  badge.hidden = n <= 0;
  badge.textContent = n > 99 ? '99+' : String(n);
  badge.className = 'bell-badge' + (S.bell.overdue > 0 ? ' danger' : ' warn');
  const btn = document.getElementById('bellBtn');
  if (btn) {
    btn.title = n > 0 ? (S.bell.overdue + ' 条逾期 · ' + S.bell.today + ' 条今日到期')
      : '暂无逾期或今日到期待办';
  }
  if (meta) {
    meta.textContent = n > 0 ? ('逾期 ' + S.bell.overdue + ' · 今日 ' + S.bell.today)
      : '暂无紧急待办';
  }
  const items = S.bell.items.slice(0, 8);
  if (!items.length) {
    list.innerHTML = '<div class="bell-empty">没有未完成的待办。点「今日待办整理」自动生成。</div>';
    return;
  }
  const today = m6Today();
  list.innerHTML = items.map(x => {
    const due = String(x.due_date || '');
    const late = due && due < today;
    const diff = late ? daysBetween(due, today) : 0;
    const tone = late ? 'danger' : due === today ? 'warn' : 'neutral';
    const tag = late ? ('逾期 ' + diff + ' 天') : (due === today ? '今天到期' : (due ? due.slice(5) : '无到期日'));
    return '<div class="bell-row" data-bell-todo="' + x.id + '" role="button" tabindex="0">' +
      '<span class="tag ' + tone + '">' + esc(tag) + '</span>' +
      '<span class="bell-t">' + esc(cut(x.title || '', 40)) + '</span>' +
      '<span class="bell-c">' + esc(cut(x.customer || '', 14)) + '</span></div>';
  }).join('');
}

function daysBetween(a, b) {
  const d1 = new Date(String(a) + 'T00:00:00');
  const d2 = new Date(String(b) + 'T00:00:00');
  if (isNaN(d1) || isNaN(d2)) return 0;
  return Math.max(1, Math.round((d2 - d1) / 86400000));
}

/* ---------------- 绑定 ---------------- */
(function m6Init() {
  // Ctrl/⌘+K：捕获阶段先接管，避免旧的「聚焦搜索框」逻辑抢走
  document.addEventListener('keydown', e => {
    const k = (e.key || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && k === 'k') {
      e.preventDefault();
      e.stopPropagation();
      if (S.cmdk.open) cmdkClose(); else cmdkOpen();
      return;
    }
    if (!S.cmdk.open) {
      if (k === '/' && document.activeElement &&
          !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) &&
          !document.activeElement.isContentEditable) {
        e.preventDefault();
        cmdkOpen();
      }
      return;
    }
    if (e.key === 'Escape') { e.preventDefault(); cmdkClose(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); cmdkMove(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); cmdkMove(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); cmdkRun(S.cmdk.idx); }
    else if (e.key === 'Tab') {
      // 焦点锁在输入框内：面板是临时态，Tab 出去反而迷失
      e.preventDefault(); cmdkMove(e.shiftKey ? -1 : 1);
    }
  }, true);

  document.addEventListener('input', e => {
    if (!e.target || e.target.id !== 'cmdkInput') return;
    S.cmdk.q = e.target.value;
    S.cmdk.idx = 0;
    S.cmdk.seq++;                       // 作废在途请求，避免旧关键词的结果盖回来
    clearTimeout(S.cmdk.timer);
    cmdkRender();
    if (S.cmdk.q.trim()) cmdkRemote(S.cmdk.q.trim());
  });

  document.addEventListener('click', e => {
    if (!e.target.closest) return;
    if (e.target.closest('[data-cmdk-close]')) cmdkClose();
    const it = e.target.closest('[data-cmdk-i]');
    if (it) cmdkRun(+it.dataset.cmdkI);
  });

  setTimeout(() => { bellBuild(); loadBell(true); }, 700);

  const prevGo = window.go;
  if (typeof prevGo === 'function') {
    window.go = function () {
      const r = prevGo.apply(this, arguments);
      setTimeout(() => { loadBell(false); }, 400);
      return r;
    };
  }
})();

/* ============================================================
   M7 · 询盘 → 报价 → 合同（2026-11-15）
   原则：不新增「报价」实体，只做界面串联——
     询盘详情 →①「生成报价单」可编辑明细 + 打印
              →②「生成合同草稿」把客户/币种/付款条款带进合同表单
   付款条款默认取合同既有默认值（预付 40% / 提单 55% / 尾款 5% / 60 天），
   可改；保存仍走既有 /api/payments/contract。
   ============================================================ */

const M7_TERMS = ['FOB', 'CIF', 'CFR', 'EXW', 'DDP', 'DAP'];
const M7_CUR = ['USD', 'CNY', 'EUR', 'GBP', 'JPY'];
const M7_SYM = { USD: '$', CNY: '¥', EUR: '€', GBP: '£', JPY: 'JP¥' };

const m7Money = (v, cur) => (M7_SYM[cur] || (cur ? cur + ' ' : '')) +
  (Number(v) || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const m7Pct = v => {
  const n = Number(v);
  if (!isFinite(n)) return 0;
  return n > 1 ? n / 100 : n;              // 允许用户填 40 或 0.4
};

/* ---------- ① 报价单 ---------- */
function m7QuoteRows(d) {
  const kw = String(d.products || '').split(/[、,，;；/]+/).map(x => x.trim()).filter(Boolean);
  const rows = (kw.length ? kw.slice(0, 5) : ['']).map(k => ({ desc: k, qty: 1, price: '' }));
  return rows;
}

function m7QuoteRowHtml(r, i) {
  const amt = (+r.qty || 0) * (+r.price || 0);
  return '<tr data-q-row="' + i + '">' +
    '<td><input class="input" data-q-f="desc" data-q-i="' + i + '" value="' + esc(r.desc || '') +
      '" placeholder="品名 / 规格 / 型号"></td>' +
    '<td><input class="input q-num" type="number" min="0" step="1" data-q-f="qty" data-q-i="' + i +
      '" value="' + (r.qty === '' ? '' : r.qty) + '"></td>' +
    '<td><input class="input q-num" type="number" min="0" step="0.01" data-q-f="price" data-q-i="' + i +
      '" value="' + (r.price === '' ? '' : r.price) + '" placeholder="0.00"></td>' +
    '<td class="q-amt" data-q-amt="' + i + '">' + m7Money(amt, '') + '</td>' +
    '<td><button type="button" class="btn btn-sm" data-q-del="' + i + '" aria-label="删除该行">✕</button></td>' +
    '</tr>';
}

function openQuoteSheet(d) {
  const rows = m7QuoteRows(d);
  const today = new Date();
  const valid = new Date(today.getTime() + 30 * 86400000);
  const iso = x => x.toISOString().slice(0, 10);
  const cust = d.customer || d.company || '（未关联客户）';

  showDrawer(true);
  $('drawerTitle').textContent = '报价单 · 由询盘带入';
  $('drawerBody').innerHTML =
    '<div class="q-head">' +
      '<div class="q-quo"><b>QUOTATION</b><span>' + esc(cust) + '</span></div>' +
      '<div class="q-meta">' +
        '<label>币种 <select class="select" id="qCur">' +
          M7_CUR.map(c => '<option value="' + c + '"' + (c === 'USD' ? ' selected' : '') + '>' +
            c + '</option>').join('') + '</select></label>' +
        '<label>贸易条款 <select class="select" id="qTerms">' +
          M7_TERMS.map(c => '<option value="' + c + '"' + (c === 'FOB' ? ' selected' : '') + '>' +
            c + '</option>').join('') + '</select></label>' +
        '<label>有效期至 <input class="input" type="date" id="qValid" value="' + iso(valid) + '"></label>' +
      '</div>' +
    '</div>' +
    '<div class="hint" style="margin:2px 0 8px">明细从询盘的「产品关键词」自动拆出；' +
      '单价需你填写，金额与合计实时计算。' + '</div>' +
    '<div class="table-wrap"><table class="table q-table"><thead><tr>' +
      '<th>品名 / 规格</th><th class="q-num">数量</th><th class="q-num">单价</th>' +
      '<th class="q-num">金额</th><th></th></tr></thead>' +
      '<tbody id="qBody">' + rows.map(m7QuoteRowHtml).join('') + '</tbody>' +
    '</table></div>' +
    '<div class="q-foot">' +
      '<button type="button" class="btn btn-sm" id="qAddRow">+ 增加一行</button>' +
      '<span class="q-total">合计 <b id="qTotal">—</b></span>' +
    '</div>' +
    '<div class="field" style="margin-top:12px"><span>付款条款</span>' +
      '<input class="input" id="qPay" value="' +
      esc('预付 40%（订单确认后）；发货前 55%；尾款 5% 于到港后 60 天内付清。') + '"></div>' +
    '<div class="field"><span>备注（报价说明 / 交期 / 包装）</span>' +
      '<textarea class="input textarea" id="qNote" rows="3" placeholder="交期、包装、质保、有效期说明…"></textarea></div>';

  $('sheetOk').textContent = '打印 / 另存 PDF';
  $('sheetOk').onclick = () => m7PrintQuote(d);
  $('sheetCancel').textContent = '取消';

  const state = { rows };

  const recalc = () => {
    const cur = $('qCur').value;
    state.rows.forEach((r, i) => {
      const cell = $('drawerBody').querySelector('[data-q-amt="' + i + '"]');
      if (cell) cell.textContent = m7Money((+r.qty || 0) * (+r.price || 0), cur);
    });
    const total = state.rows.reduce((a, r) => a + (+r.qty || 0) * (+r.price || 0), 0);
    $('qTotal').textContent = total > 0 ? m7Money(total, cur) : '—';
  };

  const rerender = () => {
    $('qBody').innerHTML = state.rows.map(m7QuoteRowHtml).join('');
    recalc();
  };

  $('qAddRow').onclick = () => { state.rows.push({ desc: '', qty: 1, price: '' }); rerender(); };
  $('qCur').onchange = recalc;
  // 重绘后按钮会重建，所以入口用函数挂回
  S.m7Quote = { state, recalc, rerender };
  recalc();
}

function m7PrintQuote(d) {
  const st = (S.m7Quote && S.m7Quote.state) || { rows: [] };
  const cur = $('qCur') ? $('qCur').value : 'USD';
  const terms = $('qTerms') ? $('qTerms').value : 'FOB';
  const valid = $('qValid') ? $('qValid').value : '';
  const pay = $('qPay') ? $('qPay').value : '';
  const note = $('qNote') ? $('qNote').value : '';
  const cust = d.customer || d.company || '';
  const total = st.rows.reduce((a, r) => a + (+r.qty || 0) * (+r.price || 0), 0);

  let area = document.getElementById('printArea');
  if (!area) {
    area = document.createElement('div');
    area.id = 'printArea';
    document.body.appendChild(area);
  }
  area.innerHTML =
    '<div class="pr-doc">' +
      '<div class="pr-head"><div class="pr-title">QUOTATION 报价单</div>' +
        '<div class="pr-sub">' + esc(cust) + '</div></div>' +
      '<table class="pr-meta"><tr>' +
        '<td>报价日期：' + new Date().toISOString().slice(0, 10) + '</td>' +
        '<td>有效期至：' + esc(valid || '—') + '</td>' +
        '<td>币种：' + esc(cur) + '</td>' +
        '<td>贸易条款：' + esc(terms) + '</td></tr></table>' +
      '<table class="pr-table"><thead><tr><th>#</th><th>品名 / 规格</th>' +
        '<th class="r">数量</th><th class="r">单价</th><th class="r">金额</th></tr></thead><tbody>' +
        st.rows.map((r, i) => '<tr><td>' + (i + 1) + '</td><td>' + esc(r.desc || '—') + '</td>' +
          '<td class="r">' + (r.qty || 0) + '</td>' +
          '<td class="r">' + m7Money(r.price || 0, cur) + '</td>' +
          '<td class="r">' + m7Money((+r.qty || 0) * (+r.price || 0), cur) + '</td></tr>').join('') +
      '</tbody><tfoot><tr><td colspan="4" class="r">合计</td>' +
        '<td class="r"><b>' + m7Money(total, cur) + '</b></td></tr></tfoot></table>' +
      '<div class="pr-sec"><b>付款条款</b><div>' + esc(pay || '—') + '</div></div>' +
      (note ? '<div class="pr-sec"><b>备注</b><div>' + esc(note) + '</div></div>' : '') +
      '<div class="pr-foot">本报价单由 InquiryCRM 生成 · 询盘 #' + esc(d.id) + '</div>' +
    '</div>';

  if (typeof window.print === 'function') {
    try { window.print(); return; } catch (e) {}
  }
  toast('已生成报价单，可用浏览器打印（当前环境不支持直接打印）', true);
}

/* ---------- ② 合同草稿 ---------- */
function openContractDraft(d) {
  const cust = d.customer || d.company || '';
  const cur = 'USD';
  const title = (cust ? cust + ' · ' : '') + String(d.subject || '合同').slice(0, 40);
  const remark = '由询盘 #' + d.id + ' 生成（' + String(d.received_at || '').slice(0, 10) + '）\n' +
                 '原始主题：' + (d.subject || '');

  showDrawer(true);
  $('drawerTitle').textContent = '新建合同 · 由询盘带入';
  $('drawerBody').innerHTML =
    '<div class="hint" style="margin-bottom:10px">客户与付款条款已按询盘带入，' +
      '请补金额与合同号后保存；保存后会出现在「收付款进度」里。</div>' +
    '<div class="form">' +
      '<div class="form-row">' +
        '<div class="field" style="flex:1"><span>客户</span>' +
          '<input class="input" value="' + esc(cust || '（未关联客户）') + '" disabled></div>' +
        '<div class="field" style="flex:0 0 130px"><span>币种</span>' +
          '<select class="select" id="cdCur">' +
          M7_CUR.map(c => '<option value="' + c + '"' + (c === cur ? ' selected' : '') + '>' +
            c + '</option>').join('') + '</select></div>' +
      '</div>' +
      '<div class="field"><span>合同标题</span>' +
        '<input class="input" id="cdTitle" value="' + esc(title) + '"></div>' +
      '<div class="form-row">' +
        '<div class="field" style="flex:1"><span>合同号</span>' +
          '<input class="input" id="cdNo" placeholder="如 OGC-2026-003"></div>' +
        '<div class="field" style="flex:1"><span>PO 号</span>' +
          '<input class="input" id="cdPo" value="' + esc(d.products ? '' : '') + '" placeholder="买方订单号"></div>' +
      '</div>' +
      '<div class="form-row">' +
        '<div class="field" style="flex:1"><span>合同货值</span>' +
          '<input class="input" id="cdValue" type="number" min="0" step="0.01" placeholder="0.00"></div>' +
        '<div class="field" style="flex:1"><span>补充协议额（可选）</span>' +
          '<input class="input" id="cdSupp" type="number" min="0" step="0.01" placeholder="0.00"></div>' +
      '</div>' +
      '<div class="sec-title" style="margin:6px 0 2px">付款条款</div>' +
      '<div class="form-row">' +
        '<div class="field" style="flex:1"><span>预付款 %</span>' +
          '<input class="input" id="cdAdv" type="number" min="0" max="100" step="1" value="40"></div>' +
        '<div class="field" style="flex:1"><span>提单款 %</span>' +
          '<input class="input" id="cdBl" type="number" min="0" max="100" step="1" value="55"></div>' +
        '<div class="field" style="flex:1"><span>尾款 %</span>' +
          '<input class="input" id="cdRet" type="number" min="0" max="100" step="1" value="5"></div>' +
        '<div class="field" style="flex:1"><span>尾款账期（天）</span>' +
          '<input class="input" id="cdDays" type="number" min="0" step="1" value="60"></div>' +
      '</div>' +
      '<div class="field-err" id="cdErr" hidden></div>' +
      '<div class="field"><span>备注</span>' +
        '<textarea class="input textarea" id="cdRemark" rows="3">' + esc(remark) + '</textarea></div>' +
    '</div>';

  $('sheetOk').textContent = '创建合同';
  $('sheetCancel').textContent = '取消';
  $('sheetOk').onclick = async () => {
    const err = $('cdErr');
    err.hidden = true;
    const pct = ['cdAdv', 'cdBl', 'cdRet'].map(id => m7Pct($(id).value));
    const sum = pct.reduce((a, b) => a + b, 0);
    if (Math.abs(sum - 1) > 0.001) {
      err.textContent = '预付款 + 提单款 + 尾款 必须合计 100%（当前 ' +
        Math.round(sum * 100) + '%）';
      err.hidden = false;
      return;
    }
    const value = +$('cdValue').value || 0;
    if (value <= 0) {
      err.textContent = '请填写合同货值（大于 0）';
      err.hidden = false;
      return;
    }
    const btn = $('sheetOk');
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = '创建中…';
    try {
      const r = await api('/api/payments/contract', {
        title: $('cdTitle').value.trim() || '合同',
        contract_no: $('cdNo').value.trim(),
        po_no: $('cdPo').value.trim(),
        customer_id: d.customer_id || 0,
        currency: $('cdCur').value,
        original_value: value,
        supplemental_value: +$('cdSupp').value || 0,
        advance_pct: pct[0], bl_pct: pct[1], retention_pct: pct[2],
        retention_days: +$('cdDays').value || 0,
        remark: $('cdRemark').value
      });
      toast(r.ok ? '合同已创建，去收付款进度查看' : (r.message || '创建失败'), !r.ok);
      if (r.ok) {
        const newId = r.id;
        closeDrawer();
        go('payments');
        if (newId) setTimeout(() => { try { selectPayProject(newId); } catch (e) {} }, 400);
      }
    } catch (e) { showError(e); }
    finally { btn.disabled = false; btn.textContent = old; }
  };
}

/* ---------- 入口：询盘详情里的两个按钮 ---------- */
(function m7Init() {
  document.addEventListener('input', e => {
    const f = e.target && e.target.dataset ? e.target.dataset.qF : '';
    if (!f || !S.m7Quote) return;
    const i = +e.target.dataset.qI;
    if (!S.m7Quote.state.rows[i]) return;
    S.m7Quote.state.rows[i][f] = e.target.value;
    S.m7Quote.recalc();
  });

  document.addEventListener('click', e => {
    if (!e.target.closest) return;
    const d = S.curInquiry;
    if (e.target.closest('#dQuote')) {
      if (!d) return toast('请先打开一个询盘', true);
      openQuoteSheet(d);
      return;
    }
    if (e.target.closest('#dContract')) {
      if (!d) return toast('请先打开一个询盘', true);
      openContractDraft(d);
      return;
    }
    // 报价单明细：增删改（委托，避免重复绑定）
    const del = e.target.closest('[data-q-del]');
    if (del && S.m7Quote) {
      const i = +del.dataset.qDel;
      if (S.m7Quote.state.rows.length <= 1) return toast('至少保留一行', true);
      S.m7Quote.state.rows.splice(i, 1);
      S.m7Quote.rerender();
    }
  });
})();

/* ============================================================
   v4.6 · 附件预览 + 抽屉宽度可调 + 客户类型手动改（2026-11-15）
   预览：图片 / PDF / 文本在右栏内嵌；其余类型给下载，不假装能预览
   宽度：拖左边缘调整，双击复位，键盘 ←→ 也可调，按人记住
   类型：客户档案里 4 选 1，存回 entity_type（复用 customer/update）
   ============================================================ */

const PV_IMG = /\.(png|jpe?g|gif|bmp|webp|svg|ico|avif)$/i;
const PV_PDF = /\.pdf$/i;
const PV_TXT = /\.(txt|md|markdown|log|csv|tsv|json|eml|xml|html?|ini|conf|ya?ml|sql|py|js|css)$/i;
const PV_DOC = /\.(docx|xlsx|xlsm|pptx|zip|jar)$/i;
const PV_MEDIA = /\.(mp3|wav|m4a|ogg|aac|flac|mp4|webm|mov|m4v|ogv)$/i;
const PV_LABEL = { image: '图片预览', pdf: 'PDF 预览', text: '文本预览',
  html: '文档内容', media: '音视频播放', archive: '压缩包清单', none: '无法内嵌预览' };

function pvKind(name) {
  const n = String(name || '');
  if (PV_IMG.test(n)) return 'image';
  if (PV_PDF.test(n)) return 'pdf';
  if (PV_MEDIA.test(n)) return 'media';
  if (PV_DOC.test(n)) return 'doc';
  if (PV_TXT.test(n)) return 'text';
  return '';
}

/* 能预览的格式变多了（Office 走服务端解析），入口按钮不再一律隐藏「预览」 */
function pvCanPreview(name) { return true; }

/* 附件预览：先问服务端这个格式该怎么呈现，再按 mode 渲染。
   图片/PDF/音视频交给浏览器原生能力，docx/xlsx/pptx/eml/zip 由服务端解出内容。 */
async function openPreview(o) {
  const kind = o.kind || 'attachment';
  const id = o.id;
  const name = o.name || ('附件 #' + id);
  const inlineUrl = '/api/file/' + id + '?kind=' + encodeURIComponent(kind) + '&inline=1';
  const dlUrl = '/api/file/' + id + '?kind=' + encodeURIComponent(kind);

  showDrawer(false);
  $('drawerTitle').textContent = name;
  $('drawerBody').innerHTML = '<div class="pv-load">正在准备预览…</div>';

  let r = {};
  try {
    r = await api('/api/preview?kind=' + encodeURIComponent(kind) + '&id=' + id);
  } catch (e) {
    r = { ok: false, mode: 'none', reason: '预览服务未响应：' + (e.message || e) };
  }

  const acts = '<div class="pv-bar">' +
    '<span class="hint">' + esc(PV_LABEL[r.mode] || '文件预览') + '</span>' +
    '<a class="btn btn-sm" href="' + dlUrl + '" download>下载原件</a>' +
    '<button class="btn btn-sm" type="button" data-pv-open="' + esc(kind) + ':' + id + '">用本机程序打开</button>' +
    (r.mode === 'pdf' || r.mode === 'media'
      ? '<a class="btn btn-sm" href="' + inlineUrl + '" target="_blank" rel="noopener">新窗口打开</a>' : '') +
    '</div>';

  const note = r.note ? '<div class="pv-note-line">' + esc(r.note) + '</div>' : '';
  const foot = '<div class="pv-foot">' + esc(name) +
    (r.size ? ' · ' + pvSize(r.size) : '') + '</div>';

  if (r.ok && r.mode === 'html') {
    $('drawerBody').innerHTML = acts + '<div class="pv-doc">' + (r.html || '') + '</div>' + note + foot;
  } else if (r.ok && r.mode === 'text') {
    $('drawerBody').innerHTML = acts +
      '<pre class="pv-text" id="pvText">' + esc(String(r.text || '').slice(0, 400000)) + '</pre>' + note + foot;
  } else if (r.ok && r.mode === 'image') {
    $('drawerBody').innerHTML = acts +
      '<div class="pv-wrap"><img class="pv-img" id="pvImg" src="' + inlineUrl +
      '" alt="' + esc(name) + '" title="点击切换 适应宽度 / 原始大小"></div>' + foot;
    const img = $('pvImg');
    if (img) img.onclick = () => img.classList.toggle('pv-orig');
  } else if (r.ok && r.mode === 'pdf') {
    $('drawerBody').innerHTML = acts +
      '<iframe class="pv-frame" src="' + inlineUrl + '" title="PDF 预览"></iframe>' +
      '<div class="hint" style="margin-top:6px">若此处空白，说明浏览器不支持内嵌 PDF，' +
      '点「新窗口打开」或「下载原件」。</div>';
  } else if (r.ok && r.mode === 'media') {
    const tag = r.media_kind === 'audio'
      ? '<audio class="pv-audio" src="' + inlineUrl + '" controls preload="metadata"></audio>'
      : '<video class="pv-video" src="' + inlineUrl + '" controls preload="metadata" playsinline></video>';
    $('drawerBody').innerHTML = acts + '<div class="pv-media">' + tag + '</div>' + foot;
  } else if (r.ok && r.mode === 'archive') {
    const items = (r.entries || []).map(x =>
      '<tr><td class="pv-mono">' + esc(x.name) + '</td><td class="num">' +
      (x.dir ? '—' : pvSize(x.size)) + '</td></tr>').join('');
    $('drawerBody').innerHTML = acts +
      '<table class="table pv-zip"><thead><tr><th>压缩包内文件</th><th class="num">大小</th></tr></thead>' +
      '<tbody>' + (items || '<tr><td colspan="2">空压缩包</td></tr>') + '</tbody></table>' + note + foot;
  } else {
    $('drawerBody').innerHTML = acts +
      '<div class="pv-nope">' +
        '<b>' + esc(r.reason || '这个格式暂不支持在线预览') + '</b>' +
        '<p>可以直接「下载原件」，或点「用本机程序打开」让系统用 Office / 解压软件打开' +
        '（仅本机访问时可用）。</p>' +
        '<p class="hint">已支持预览：图片、PDF、Word(docx)、Excel(xlsx)、PPT(pptx)、' +
        'CSV/TSV、文本、邮件(eml)、压缩包清单、音频、视频。</p>' +
      '</div>' + foot;
  }

  const ob = $('drawerBody').querySelector('[data-pv-open]');
  if (ob) ob.onclick = async () => {
    const v = String(ob.dataset.pvOpen || '').split(':');
    try {
      const d = await api('/api/file/open', { kind: v[0], id: +v[1] });
      toast(d.ok ? (d.message || '已打开') : (d.message || '打开失败'), !d.ok);
    } catch (e) { toast('打开失败：' + (e.message || e), true); }
  };
}

function pvSize(n) {
  const v = +n || 0;
  if (v < 1024) return v + ' B';
  if (v < 1048576) return (v / 1024).toFixed(1) + ' KB';
  if (v < 1073741824) return (v / 1048576).toFixed(1) + ' MB';
  return (v / 1073741824).toFixed(2) + ' GB';
}

/* ---------------- 抽屉宽度：拖动 / 键盘 / 双击复位 ---------------- */
const DRAWER_W_KEY = 'crm.drawer.w';

function drawerWidthInit() {
  const el = document.getElementById('drawer');
  if (!el || el.dataset.gripOn === '1') return;
  el.dataset.gripOn = '1';

  const saved = +(localStorage.getItem(DRAWER_W_KEY) || 0);
  if (saved >= 360) drawerApplyWidth(el, saved, false);

  const grip = document.createElement('div');
  grip.className = 'drawer-grip';
  grip.tabIndex = 0;
  grip.title = '拖动调整宽度（双击恢复默认，聚焦后可用 ← → 调）';
  grip.setAttribute('role', 'separator');
  grip.setAttribute('aria-label', '调整右栏宽度');
  grip.setAttribute('aria-orientation', 'vertical');
  el.insertBefore(grip, el.firstChild);

  const clamp = w => Math.max(360, Math.min(Math.min(980, window.innerWidth - 320), w));

  let dragging = false, sx = 0, sw = 0, lastW = 0;
  grip.addEventListener('pointerdown', e => {
    dragging = true;
    sx = e.clientX;
    sw = el.getBoundingClientRect().width || parseFloat(el.style.width) || 480;
    lastW = sw;
    try { grip.setPointerCapture(e.pointerId); } catch (err) {}
    document.body.classList.add('drawer-resizing');
    e.preventDefault();
  });
  grip.addEventListener('pointermove', e => {
    if (!dragging) return;
    lastW = clamp(sw - (e.clientX - sx));
    drawerApplyWidth(el, lastW, false);
  });
  // 记住「实际应用过的宽度」，不要松手时再量一次（有些环境量不到）
  const end = () => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove('drawer-resizing');
    if (lastW) localStorage.setItem(DRAWER_W_KEY, String(Math.round(lastW)));
  };
  grip.addEventListener('pointerup', end);
  grip.addEventListener('pointercancel', end);
  grip.addEventListener('lostpointercapture', end);

  grip.addEventListener('dblclick', () => {
    el.style.width = '';
    el.style.flexBasis = '';
    localStorage.removeItem(DRAWER_W_KEY);
    toast('右栏宽度已恢复默认');
  });
  grip.addEventListener('keydown', e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const cur = parseFloat(el.style.width) || el.getBoundingClientRect().width || 480;
    const next = clamp(cur + (e.key === 'ArrowLeft' ? 40 : -40));
    drawerApplyWidth(el, next, true);
    lastW = next;
  });
}

function drawerApplyWidth(el, w, persist) {
  el.style.width = Math.round(w) + 'px';
  el.style.flexBasis = Math.round(w) + 'px';
  if (persist) localStorage.setItem(DRAWER_W_KEY, String(Math.round(w)));
}

/* ---------------- 客户类型：手动改 ---------------- */
function bindTypePicker(root, current, meta) {
  const picker = root.querySelector('#typePicker');
  const hidden = root.querySelector('#cTypeInput');
  if (!picker || !hidden) return;
  hidden.value = current || 'unknown';
  const paint = v => {
    Array.prototype.forEach.call(picker.querySelectorAll('[data-et]'), b => {
      b.classList.toggle('on', b.dataset.et === v);
      b.setAttribute('aria-pressed', b.dataset.et === v ? 'true' : 'false');
    });
  };
  paint(hidden.value);
  picker.addEventListener('click', e => {
    const b = e.target.closest('[data-et]');
    if (!b) return;
    hidden.value = b.dataset.et;
    paint(hidden.value);
    const hint = root.querySelector('#typeHint');
    if (hint) hint.textContent = '已改为「' + (ETYPE[hidden.value] || [hidden.value])[0] +
      '」，点下方「保存客户资料」后生效';
  });
  const hint = root.querySelector('#typeHint');
  if (hint && meta) {
    const conf = Math.round((meta.confidence || 0) * 100);
    hint.textContent = '自动判定：' + (ETYPE[meta.auto] || ['—'])[0] +
      (conf ? ' · 置信度 ' + conf + '%' : '') +
      (meta.evidence ? ' · 依据：' + String(meta.evidence).slice(0, 60) : '');
  }
}

/* ---------------- 入口：把预览按钮挂到附件表 ---------------- */
(function v46Init() {
  // 附件表：文件名可点预览，操作区加「预览」
  document.addEventListener('click', e => {
    if (!e.target.closest) return;
    const pv = e.target.closest('[data-pv]');
    if (pv) {
      openPreview({ id: +pv.dataset.pv, kind: pv.dataset.pvKind || 'attachment',
                    name: pv.dataset.pvName || '' });
    }
  });

  drawerWidthInit();
  setTimeout(drawerWidthInit, 600);
})();

/* ============================================================
   M8 · 草稿自动保存 + 即时校验（2026-11-15）
   场景：合同草稿、客户资料这类长表单，写到一半切走/关窗口不该丢。
   做法：本地草稿（localStorage），打开时提示「有未提交的草稿」，
        填错立即标红而不是等提交才报错。
   边界：草稿只在本地，不上传；提交成功即清除。
   ============================================================ */

const DRAFT_KEY = 'crm.drafts.v1';
const DRAFT_MAX_AGE = 7 * 86400000;      // 7 天后自动丢弃

function draftStore() {
  try { return JSON.parse(localStorage.getItem(DRAFT_KEY) || '{}') || {}; }
  catch (e) { return {}; }
}

function draftSave(key, data) {
  if (!key) return;
  try {
    const all = draftStore();
    all[key] = { t: Date.now(), data };
    localStorage.setItem(DRAFT_KEY, JSON.stringify(all));
  } catch (e) {}
}

function draftLoad(key) {
  const d = draftStore()[key];
  if (!d) return null;
  if (Date.now() - (d.t || 0) > DRAFT_MAX_AGE) { draftClear(key); return null; }
  return d;
}

function draftClear(key) {
  try {
    const all = draftStore();
    delete all[key];
    localStorage.setItem(DRAFT_KEY, JSON.stringify(all));
  } catch (e) {}
}

/* 收集表单当前值：[id] 与 [data-k] 都收，忽略按钮 */
function draftCollect(root) {
  const out = {};
  if (!root) return out;
  Array.prototype.forEach.call(
    root.querySelectorAll('input,select,textarea'), el => {
      const k = el.id || el.dataset.k;
      if (!k) return;
      if (el.type === 'checkbox') out[k] = el.checked ? 1 : 0;
      else out[k] = el.value;
    });
  return out;
}

function draftApply(root, data) {
  if (!root || !data) return;
  Object.keys(data).forEach(k => {
    let el = null;
    try {
      el = root.querySelector('#' + (window.CSS && CSS.escape ? CSS.escape(k) : k));
    } catch (e) {}
    if (!el) el = root.querySelector('[data-k="' + k + '"]');
    if (!el) return;
    if (el.type === 'checkbox') el.checked = !!data[k];
    else el.value = data[k];
    // 通知依赖该字段的联动（列如金额重算）
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

function draftBind(key, root) {
  if (!key || !root || root.dataset.draftKey === key) return;
  root.dataset.draftKey = key;
  let timer = 0;
  const save = () => {
    const data = draftCollect(root);
    const hasValue = Object.keys(data).some(k => String(data[k] || '').trim() !== '');
    if (hasValue) draftSave(key, data);
  };
  root.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(save, 700); });
  root.addEventListener('change', () => { clearTimeout(timer); timer = setTimeout(save, 700); });
}

function draftOffer(key, root, note) {
  const d = draftLoad(key);
  if (!d || !root) return;
  const mins = Math.max(1, Math.round((Date.now() - d.t) / 60000));
  const bar = document.createElement('div');
  bar.className = 'draft-bar';
  bar.innerHTML = '<span class="db-t">发现 ' + mins + ' 分钟前未提交的草稿' +
    (note ? '（' + esc(note) + '）' : '') + '</span>' +
    '<button type="button" class="btn btn-sm btn-primary" data-draft="apply">恢复</button>' +
    '<button type="button" class="btn btn-sm" data-draft="drop">丢弃</button>';
  root.insertBefore(bar, root.firstChild);
  bar.querySelector('[data-draft="apply"]').onclick = () => {
    draftApply(root, d.data);
    bar.remove();
    toast('已恢复草稿，核对后再提交');
  };
  bar.querySelector('[data-draft="drop"]').onclick = () => {
    draftClear(key);
    bar.remove();
  };
}

/* ---------------- 即时校验 ---------------- */
const V46_RULES = {
  email: v => !v || /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v) || '邮箱格式不正确',
  url: v => !v || /^https?:\/\/[^\s]+\.[^\s]+/i.test(v) || '网址需以 http:// 或 https:// 开头',
  money: v => v === '' || (isFinite(+v) && +v >= 0) || '金额需为不小于 0 的数字',
  pct: v => v === '' || (isFinite(+v) && +v >= 0 && +v <= 100) || '百分比需在 0–100 之间',
  phone: v => !v || /^[\d+\-() ]{6,20}$/.test(v) || '电话只允许数字、+、-、括号和空格'
};

function v46Check(el) {
  const rule = V46_RULES[el.dataset.v];
  if (!rule) return true;
  const msg = rule(String(el.value || '').trim());
  const box = el.closest('.field') || el.parentNode;
  let err = box.querySelector('.field-err');
  if (msg === true) {
    el.classList.remove('is-error');
    if (err) err.remove();
    return true;
  }
  el.classList.add('is-error');
  if (!err) {
    err = document.createElement('div');
    err.className = 'field-err';
    box.appendChild(err);
  }
  err.textContent = msg;
  return false;
}

function v46BindValidate(root) {
  if (!root || root.dataset.valOn === '1') return;
  root.dataset.valOn = '1';
  root.addEventListener('input', e => {
    if (e.target && e.target.dataset && e.target.dataset.v) v46Check(e.target);
  });
  root.addEventListener('blur', e => {
    if (e.target && e.target.dataset && e.target.dataset.v) v46Check(e.target);
  }, true);
}

function v46ValidateAll(root) {
  let ok = true, first = null;
  if (!root) return true;
  Array.prototype.forEach.call(root.querySelectorAll('[data-v]'), el => {
    if (!v46Check(el)) { ok = false; if (!first) first = el; }
  });
  if (first) {
    try { first.focus({ preventScroll: false }); } catch (e) {}
    toast('有字段填写不正确，已标红', true);
  }
  return ok;
}

/* ---------------- 接上已有表单 ---------------- */
(function m8Init() {
  // 客户档案：草稿 + email/website 校验
  const _openCustomer = window.openCustomer;
  if (typeof _openCustomer === 'function') {
    window.openCustomer = function (id) {
      const r = _openCustomer.apply(this, arguments);
      const run = () => {
        const body = document.getElementById('drawerBody');
        if (!body || !document.getElementById('cSave')) return;
        const em = body.querySelector('[data-k="email"]');
        if (em) em.dataset.v = 'email';
        const wb = body.querySelector('[data-k="website"]');
        if (wb) wb.dataset.v = 'url';
        v46BindValidate(body);
        draftOffer('customer-' + id, body, '客户资料');
        draftBind('customer-' + id, body);
      };
      setTimeout(run, 260);
      return r;
    };
  }

  // 合同草稿：草稿 + 金额/比例校验；提交成功清草稿
  const _contract = window.openContractDraft;
  if (typeof _contract === 'function') {
    window.openContractDraft = function (d) {
      const r = _contract.apply(this, arguments);
      setTimeout(() => {
        const body = document.getElementById('drawerBody');
        if (!body || !document.getElementById('cdValue')) return;
        ['cdValue', 'cdSupp'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.dataset.v = 'money';
        });
        ['cdAdv', 'cdBl', 'cdRet'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.dataset.v = 'pct';
        });
        v46BindValidate(body);
        draftOffer('contract-draft', body, '合同草稿');
        draftBind('contract-draft', body);
      }, 200);
      return r;
    };
  }

  // 报价单：草稿（按询盘区分）
  const _quote = window.openQuoteSheet;
  if (typeof _quote === 'function') {
    window.openQuoteSheet = function (d) {
      const r = _quote.apply(this, arguments);
      setTimeout(() => {
        const body = document.getElementById('drawerBody');
        if (!body) return;
        draftBind('quote-' + (d && d.id ? d.id : 0), body);
      }, 200);
      return r;
    };
  }

  // 表单提交入口统一先校验（拦截 is-error 的表单）
  document.addEventListener('click', e => {
    if (!e.target.closest) return;
    const ok = e.target.closest('#cSave, #sheetOk');
    if (!ok) return;
    const body = document.getElementById('drawerBody');
    if (!body) return;
    if (body.querySelector('[data-v]') && !v46ValidateAll(body)) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    // 校验通过 → 清掉本表单草稿（提交成功与否由各自逻辑决定）
    const key = body.dataset.draftKey;
    if (key) setTimeout(() => {
      const dr = document.getElementById('drawer');
      if (document.getElementById('drawerBody') === body &&
          dr && !dr.classList.contains('show')) draftClear(key);
    }, 1200);
  }, true);
})();


/* ============================================================
   Q · 客户 360：重复处理与邮箱快捷选项（2026-11-15）
   三件事：
   1) 邮箱字段给「常用邮箱 / 历史邮件地址」快捷选择（含出现次数与来源）；
   2) 档案里列出疑似重复记录，可一键并入本档案（内联确认，不弹窗）；
   3) 「合并到其他客户…」把自己并入指定档案：搜索 → 预览影响 → 确认 → 可撤销。
   原则：合并只改归属、不删数据；每次合并都写 entity_merge_log，可一键撤销。
   ============================================================ */

/* ---------- 1. 邮箱快捷选项 ---------- */
async function initEmailPicker(d) {
  const input = $('cEmail'), pop = $('cEmailPop'), btn = $('cEmailPick');
  const list = $('cEmailList');
  if (!input || !pop || !btn) return;
  let items = [];
  try {
    const r = await api('/api/customer/emails?id=' + d.id);
    items = (r && r.items) || [];
  } catch (e) { items = []; }
  if (list) {
    list.innerHTML = items.map(x => '<option value="' + esc(x.email) + '"></option>').join('');
  }
  if (!items.length) {
    btn.disabled = true;
    btn.title = '还没有历史邮件地址：收过或发过邮件后会自动出现在这里';
    return;
  }
  btn.disabled = false;
  const render = () => {
    pop.innerHTML = '<div class="ep-head">该客户的邮件地址（按出现次数排序）</div>' +
      items.map(x => '<button type="button" class="ep-item" data-em="' + esc(x.email) + '">' +
        '<span class="ep-a">' + esc(x.email) + '</span>' +
        '<span class="ep-m">' + (x.count || 0) + ' 次' +
          (x.sources && x.sources.length ? ' · ' + esc(x.sources.join(' / ')) : '') +
          (x.last_at ? ' · 最近 ' + esc(String(x.last_at).slice(0, 10)) : '') + '</span>' +
        (x.is_current ? '<span class="tag neutral">当前</span>' : '') +
        '</button>').join('') +
      '<div class="ep-foot">点一项填入邮箱，再点「保存客户资料」生效</div>';
    pop.querySelectorAll('[data-em]').forEach(b => {
      b.onclick = () => {
        input.value = b.dataset.em;
        pop.hidden = true;
        btn.setAttribute('aria-expanded', 'false');
        toast('已填入 ' + b.dataset.em + '，记得保存');
      };
    });
  };
  btn.onclick = e => {
    e.stopPropagation();
    const willOpen = pop.hidden;
    if (willOpen) render();
    pop.hidden = !willOpen;
    btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
  };
  document.addEventListener('click', ev => {
    if (pop.hidden) return;
    if (pop.contains(ev.target) || ev.target === btn) return;
    pop.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
  });
}

/* ---------- 2. 疑似重复 ---------- */
async function loadDuplicates(cid) {
  const box = $('dupBox');
  if (!box) return;
  try {
    const r = await api('/api/customer/duplicates?id=' + cid);
    const items = (r && r.items) || [];
    if (!items.length) {
      box.innerHTML = '<div class="hint">没发现疑似重复的记录。' +
        '判定依据：企业邮箱域名 / 规范化公司名 / 电话后 9 位 / 名称相似度 ≥ 0.86。</div>';
      return;
    }
    box.innerHTML = items.map(x => {
      const keys = (x.keys || []).map(k =>
        '<span class="dup-key">' + esc(k.key) + ' · ' + esc(String(k.value)) + '</span>').join('');
      const conf = (x.conflicts || []).map(k =>
        '<span class="dup-conf" title="两边取值不同，合并后保留本档案的值">冲突 ' +
        esc(k.field) + '</span>').join('');
      return '<div class="dup-row" data-dup="' + x.id + '">' +
        '<div class="dup-main"><b>' + esc(cut(x.name, 36)) + '</b>' +
          '<span class="dup-meta">' + esc(x.type_label) +
            (x.email ? ' · ' + esc(x.email) : '') +
            (x.country ? ' · ' + esc(x.country) : '') +
            ' · 询盘 ' + (x.inquiries || 0) + '</span>' +
          '<div class="dup-keys">' + keys + conf + '</div></div>' +
        '<div class="dup-act">' +
          '<button type="button" class="btn btn-sm" data-dup-open="' + x.id + '">查看</button>' +
          '<button type="button" class="btn btn-sm btn-primary" data-dup-merge="' + x.id + '">并入本档案</button>' +
        '</div><div class="dup-confirm" hidden></div></div>';
    }).join('');
    box.querySelectorAll('[data-dup-open]').forEach(b => {
      b.onclick = () => openCustomer(+b.dataset.dupOpen);
    });
    box.querySelectorAll('[data-dup-merge]').forEach(b => {
      b.onclick = () => askMergeInto(cid, +b.dataset.dupMerge, b.closest('.dup-row'));
    });
  } catch (e) {
    box.innerHTML = '<div class="hint">比对失败：' + esc(e.message || e) + '</div>';
  }
}

/* 内联确认：不弹窗、不打断，点错再点一次就收起 */
function askMergeInto(keepId, mergeId, row) {
  const c = row.querySelector('.dup-confirm');
  if (!c) return;
  if (!c.hidden) { c.hidden = true; return; }
  c.hidden = false;
  c.innerHTML = '<span class="hint">把这条并入本档案？它的询盘 / 待办 / 合同 / 项目会一起转过来，合并后可撤销。</span>' +
    '<input class="input" data-reason placeholder="备注（可选），如：同一家公司的两种写法" maxlength="120">' +
    '<button type="button" class="btn btn-sm btn-primary" data-do>确认并入</button>' +
    '<button type="button" class="btn btn-sm" data-cancel>取消</button>';
  c.querySelector('[data-cancel]').onclick = () => { c.hidden = true; };
  c.querySelector('[data-do]').onclick = () => {
    const rs = c.querySelector('[data-reason]');
    runMerge(keepId, mergeId, rs ? rs.value : '');
  };
}

async function runMerge(keepId, mergeId, reason) {
  try {
    const r = await api('/api/customer/merge',
      { keep_id: keepId, merge_id: mergeId, reason: reason || '' });
    toast(r.message, !r.ok);
    if (!r.ok) return;
    closeDrawer();
    await loadCustomers();
    undoToast('已合并客户档案', { log_id: r.log_id || 0 },
      async () => { await loadCustomers(); }, '/api/merge/undo');
  } catch (e) { showError(e); }
}

/* ---------- 3. 合并到指定档案 ---------- */
function closeMergePicker() {
  const m = $('mergePickerMask');
  if (m) m.remove();
}

async function openMergePicker(sourceId, sourceName) {
  closeMergePicker();
  const mask = document.createElement('div');
  mask.id = 'mergePickerMask';
  mask.className = 'picker-mask';
  mask.innerHTML =
    '<div class="picker" role="dialog" aria-modal="true" aria-label="选择要并入的客户档案">' +
      '<div class="picker-head"><h2>把「' + esc(cut(sourceName, 28)) + '」并入哪个档案？</h2>' +
        '<button type="button" class="icon-btn" data-close aria-label="关闭">✕</button></div>' +
      '<div class="picker-body">' +
        '<input class="input" id="mergeQ" placeholder="搜索公司名 / 联系人 / 邮箱 / 国家" autocomplete="off">' +
        '<div class="picker-list" id="mergeList"><div class="hint">输入关键词搜索；留空显示最近 30 个客户</div></div>' +
      '</div>' +
    '</div>';
  document.body.appendChild(mask);
  const q = $('mergeQ');
  const listBox = $('mergeList');
  mask.querySelector('[data-close]').onclick = closeMergePicker;
  mask.onclick = e => { if (e.target === mask) closeMergePicker(); };
  document.addEventListener('keydown', function esc(ev) {
    if (ev.key === 'Escape') { closeMergePicker(); document.removeEventListener('keydown', esc); }
  });
  q.focus();

  const paint = rows => {
    const items = (rows || []).filter(x => +x.id !== sourceId);
    if (!items.length) {
      listBox.innerHTML = '<div class="hint">没有匹配的客户。换个关键词，或先新建客户档案。</div>';
      return;
    }
    listBox.innerHTML = items.slice(0, 40).map(x => {
      const nm = x.company_name || ('客户 #' + x.id);
      return '<button type="button" class="pk-row" data-keep="' + x.id + '">' +
        '<span class="pk-n">' + esc(cut(nm, 38)) + '</span>' +
        '<span class="pk-m">' + esc([x.email, x.country, x.entity_type && (ETYPE[x.entity_type] || [''])[0]]
          .filter(Boolean).join(' · ') || '—') + '</span>' +
        '<span class="pk-go">选择 →</span></button>';
    }).join('');
    listBox.querySelectorAll('[data-keep]').forEach(b => {
      b.onclick = () => showMergePreview(sourceId, sourceName, +b.dataset.keep);
    });
  };

  try {
    const d = await api('/api/customers?page=1');
    paint((d && d.items) || []);
  } catch (e) { listBox.innerHTML = '<div class="hint">读取客户列表失败</div>'; }

  let timer = 0;
  q.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const d = await api('/api/customers?q=' + encodeURIComponent(q.value.trim()));
        paint((d && d.items) || []);
      } catch (e) { listBox.innerHTML = '<div class="hint">搜索失败</div>'; }
    }, 240);
  });
}

async function showMergePreview(sourceId, sourceName, keepId) {
  const box = document.querySelector('#mergePickerMask .picker-body');
  if (!box) return;
  let p;
  try {
    p = await api('/api/customer/merge-preview?keep=' + keepId + '&merge=' + sourceId);
  } catch (e) { return showError(e); }
  if (!p.ok) return toast(p.message, true);
  const moves = (p.moves || []).map(m =>
    '<span class="mv-chip">' + esc(m.label) + ' <b>' + m.count + '</b></span>').join('') ||
    '<span class="hint">没有其它关联记录需要转移</span>';
  const conf = (p.conflicts || []).map(c =>
    '<div class="mv-line">' + esc(c.field) + '：' +
      (c.fill ? '<span class="hint">用被并入方的值补上空字段</span>'
        : c.preserve_contact
          ? '主值保留「' + esc(cut(c.keep, 24)) + '」，「' + esc(cut(c.merge, 24)) + '」将自动并入多联系人列表（不丢失）'
          : '保留「' + esc(cut(c.keep, 24)) + '」，原「' + esc(cut(c.merge, 24)) + '」留存于合并审计记录') +
    '</div>').join('');
  document.querySelector('#mergePickerMask .picker').innerHTML =
    '<div class="picker-head"><h2>确认合并</h2>' +
      '<button type="button" class="icon-btn" data-close aria-label="关闭">✕</button></div>' +
    '<div class="picker-body">' +
      '<div class="mv-title">把「<b>' + esc(cut(sourceName, 26)) + '</b>」并入「<b>' +
        esc(cut(p.keep.name, 26)) + '</b>」</div>' +
      '<div class="mv-sub">合并后只保留「' + esc(cut(p.keep.name, 26)) +
        '」一条，被并入的记录标记为已合并，随时可撤销。</div>' +
      '<div class="sec-title">将转移的关联记录</div><div class="mv-chips">' + moves + '</div>' +
      (conf ? '<div class="sec-title">字段差异处理</div>' + conf : '') +
      '<label class="field" style="margin-top:10px"><span>合并备注（可选）</span>' +
        '<input class="input" id="mvReason" maxlength="120" placeholder="例如：同一家公司的两个拼写，已电话确认"></label>' +
      '<div class="mv-acts"><button type="button" class="btn" data-back>← 重新选择</button>' +
        '<button type="button" class="btn btn-primary" id="mvDo">确认合并</button></div>' +
    '</div>';
  const mask = document.getElementById('mergePickerMask');
  mask.querySelector('[data-close]').onclick = closeMergePicker;
  mask.querySelector('[data-back]').onclick = () => { closeMergePicker(); openMergePicker(sourceId, sourceName); };
  mask.querySelector('#mvDo').onclick = async () => {
    // 注意：必须先把备注读出来再关面板，否则节点被移除后取不到值
    const reasonEl = document.getElementById('mvReason');
    const reason = reasonEl ? reasonEl.value : '';
    const btn = mask.querySelector('#mvDo');
    btn.disabled = true; btn.textContent = '合并中…';
    closeMergePicker();
    await runMerge(keepId, sourceId, reason);
  };
}


/* ============================================================
   R · 可编辑思维导图（mind-elixir 5.2.1，MIT，已本地 vendor）
   替换原来的静态 SVG：节点可拖动换父级、双击改名、Tab/Enter 增删，
   画布可缩放平移；改动 1.5 秒后自动落库，也可手动「保存」。
   落盘走 /api/project/map（整树 diff），不逐节点发请求。
   ============================================================ */
S.map = S.map || { me: null, pid: 0, snapshot: '', timer: 0, saving: false };

function ensureMapAssets() {
  if (window.MindElixir) return Promise.resolve(true);
  return new Promise(resolve => {
    if (!document.getElementById('meCss')) {
      const l = document.createElement('link');
      l.id = 'meCss'; l.rel = 'stylesheet'; l.href = '/static/vendor/mind-elixir.css';
      document.head.appendChild(l);
    }
    const sc = document.createElement('script');
    sc.src = '/static/vendor/mind-elixir.js';
    sc.onload = () => resolve(!!window.MindElixir);
    sc.onerror = () => resolve(false);
    document.head.appendChild(sc);
  });
}

/* 库只接受单个根节点：多个根时包一层虚拟根，保存时再剥掉 */
function treeToMapData(roots, projectName) {
  const conv = list => (list || []).map(n => ({
    id: String(n.id), topic: (n.title || '未命名').slice(0, 200),
    children: conv(n.children || []),
  }));
  // 只有一个根时直接用它当画布根（多数项目本来就有「项目名」根节点），
  // 否则会出现「项目名 → 项目名」两层重复。
  if ((roots || []).length === 1 && roots[0]) {
    const one = conv([roots[0]])[0];
    if (one) return one;
  }
  return { id: '__root__', topic: projectName || '项目', children: conv(roots) };
}

function mapDataToTree(nodeData) {
  const pick = nd => ({
    id: /^\d+$/.test(String(nd.id)) ? Number(nd.id) : null,
    topic: String(nd.topic || '').trim(),
    children: (nd.children || []).map(pick),
  });
  if (!nodeData) return [];
  if (String(nodeData.id) === '__root__') return (nodeData.children || []).map(pick);
  return [pick(nodeData)];
}

function mapSetState(txt, tone) {
  const el = $('mapState');
  if (!el) return;
  el.textContent = txt || '';
  el.className = 'mt-state' + (tone ? ' is-' + tone : '');
}

function mapCurrent() {
  const me = S.map.me;
  if (!me) return null;
  return me.currentNode || (me.currentNodes && me.currentNodes[0]) || null;
}

async function saveMap(manual) {
  const st = S.map;
  if (!st.me || !st.pid || st.saving) return;
  let data = null;
  try { data = st.me.getData(); } catch (e) { data = null; }
  if (!data) return;
  const nodes = mapDataToTree(data.nodeData || data);
  st.saving = true;
  mapSetState(manual ? '保存中…' : '自动保存中…');
  try {
    const r = await api('/api/project/map', { project_id: st.pid, nodes: nodes });
    if (r.ok) {
      mapSetState('已保存 ' + new Date().toLocaleTimeString('zh-CN', { hour12: false }), 'ok');
      st.snapshot = JSON.stringify(nodes);
      if (manual) toast(r.message);
      const t = await api('/api/projects/' + st.pid + '/tree');
      if (t && t.ok) { S.tree = t; renderDocList(); }
    } else {
      mapSetState('保存失败：' + (r.message || ''), 'err');
      toast(r.message || '保存失败', true);
    }
  } catch (e) {
    mapSetState('保存失败，稍后自动重试', 'err');
    if (manual) showError(e);
  } finally {
    st.saving = false;
  }
}

/* 改动检测不依赖库的事件名（版本间有差异），直接比对快照。
   库在「改名提交 / 增删 / 拖拽」后才更新内部数据，不会把半截输入写库。 */
function startMapAutosave() {
  stopMapAutosave();
  S.map.timer = setInterval(() => {
    const st = S.map;
    if (!st.me || st.saving) return;
    try {
      const data = st.me.getData();
      const nodes = mapDataToTree(data.nodeData || data);
      const sig = JSON.stringify(nodes);
      if (sig !== st.snapshot) { st.snapshot = sig; saveMap(false); }
    } catch (e) { /* 库尚未就绪 */ }
  }, 1500);
}
function stopMapAutosave() {
  if (S.map.timer) { clearInterval(S.map.timer); S.map.timer = 0; }
}

async function renderMindMap() {
  const area = $('treeArea');
  if (!area) return;
  if (!S.project) { area.innerHTML = '<div class="empty">请先选择或新建一个项目</div>'; return; }
  const roots = (S.tree && S.tree.roots) || [];
  const name = (S.tree && S.tree.item && S.tree.item.name) || '项目';
  if (!roots.length) {
    area.innerHTML = '<div class="empty">这个项目还没有节点。点「+ 节点」创建，' +
      '或上传合同 / 报价单自动生成。</div>';
    return;
  }
  area.innerHTML = '<div class="map-wrap" id="mapWrap">' +
    '<div class="hint" style="padding:16px">正在加载导图引擎…</div></div>';
  const ok = await ensureMapAssets();
  if (!ok || !window.MindElixir) {
    area.innerHTML = '<div class="hint" style="margin-bottom:8px">导图组件未加载，已退回静态图' +
      '（检查 web/vendor/mind-elixir.js 是否存在）</div><div id="fallbackMind"></div>';
    return renderMindSVGTo($('fallbackMind'));
  }
  const wrap = $('mapWrap');
  wrap.innerHTML = '';
  try {
    const me = new window.MindElixir({
      el: wrap, direction: window.MindElixir.SIDE, draggable: true,
      contextMenu: true, toolBar: false, keypress: true, editable: true,
      overflowHidden: false, scaleMin: 0.35, scaleMax: 2.4,
    });
    me.init({ nodeData: treeToMapData(roots, name) });
    S.map.me = me;
    S.map.pid = S.project;
    S.map.snapshot = JSON.stringify(mapDataToTree(treeToMapData(roots, name)));
    mapSetState('自动保存已开启', 'ok');
    startMapAutosave();
  } catch (e) {
    area.innerHTML = '<div class="hint">导图初始化失败：' + esc(e.message || e) +
      '，已退回静态图</div><div id="fallbackMind"></div>';
    renderMindSVGTo($('fallbackMind'));
  }
}

/* 静态 SVG 备用渲染（原 renderMindSVG 的逻辑，输出到指定容器） */
function renderMindSVGTo(holder) {
  const nodes = (S.graph && S.graph.nodes) || [];
  if (!holder) return;
  holder.innerHTML = nodes.length ? svgLayout(nodes, [], [])
    : '<div class="empty">暂无节点</div>';
  holder.querySelectorAll('[data-node]').forEach(el => {
    el.onclick = () => openNode(parseInt(el.dataset.node));
  });
}

/* ---------- 工具栏 ---------- */
(function bindMapToolbar() {
  const tb = $('mapToolbar');
  if (!tb) return;
  tb.addEventListener('click', e => {
    const b = e.target.closest('[data-map]');
    if (!b) return;
    const act = b.dataset.map;
    if (act === 'save') return saveMap(true);
    const me = S.map.me;
    if (!me) return toast('导图还没加载好', true);
    const cur = mapCurrent();
    try {
      if (act === 'child') {
        if (!cur) return toast('请先在画布上点选一个节点', true);
        if (cur) me.selectNode && me.selectNode(cur);
        me.addChild();
      } else if (act === 'sibling') {
        if (!cur) return toast('请先点选一个节点', true);
        if (!cur.parent) return toast('根节点没有同级，请用「+ 子节点」', true);
        me.insertSibling('after');
      } else if (act === 'edit') {
        if (!cur) return toast('请先点选一个节点', true);
        me.beginEdit();
      } else if (act === 'remove') {
        if (!cur) return toast('请先点选一个节点', true);
        if (!cur.parent) return toast('根节点不能删除', true);
        me.removeNode(cur);
      } else if (act === 'in') {
        me.scale(Math.min(2.4, (me.scaleVal || 1) * 1.15));
      } else if (act === 'out') {
        me.scale(Math.max(0.35, (me.scaleVal || 1) * 0.87));
      } else if (act === 'center') {
        me.toCenter();
      }
    } catch (err) { toast('操作失败：' + (err.message || err), true); }
  });
})();

/* 切换项目时先停掉自动保存，避免把 A 项目的内容写进 B 项目 */
(function wrapSelectProject() {
  if (typeof selectProject !== 'function') return;
  const orig = selectProject;
  window.selectProject = selectProject = async function (pid) {
    if (S.map.pid && S.map.pid !== pid) {
      stopMapAutosave();
      S.map.me = null;
      S.map.pid = 0;
      S.map.snapshot = '';
    }
    return orig.apply(this, arguments);
  };
})();

/* 离开知识树视图时也停掉定时器 */
(function wrapGoForMap() {
  if (typeof go !== 'function') return;
  const origGo = go;
  window.go = go = function (view) {
    if (view !== 'knowledge' && view !== 'projects') {
      stopMapAutosave();
      S.map.me = null;
    }
    return origGo.apply(this, arguments);
  };
})();


/* ============================================================
   S · 概览页：全球客户分布（高德 JS API，2026-11-15）
   有 Key 时画地图与气泡；没有 Key 时退回「国家清单」，功能不残缺。
   国家名归一化在服务端完成（geo.py），前端只负责画。
   ============================================================ */
S.geo = S.geo || { items: [], key: '', sec: '', map: null, markers: [], loading: false };

function loadAMap(key, sec) {
  if (window.AMap) return Promise.resolve(true);
  if (S.geo.loading) return S.geo.loading;
  S.geo.loading = new Promise(resolve => {
    if (sec) {
      window._AMapSecurityConfig = { securityJsCode: sec };
    }
    const s = document.createElement('script');
    s.src = 'https://webapi.amap.com/maps?v=2.0&key=' + encodeURIComponent(key) +
      '&plugin=AMap.Scale,AMap.ToolBar';
    s.onload = () => { S.geo.loading = null; resolve(!!window.AMap); };
    s.onerror = () => { S.geo.loading = null; resolve(false); };
    document.head.appendChild(s);
  });
  return S.geo.loading;
}

async function loadGeo() {
  const box = $('geoBox');
  if (!box) return;
  try {
    const d = await api('/api/customer/geo');
    S.geo = S.geo || { items: [], key: '', sec: '', map: null, markers: [], loading: false };
    S.geo.items = d.items || [];
    S.geo.key = d.amap_key || '';
    S.geo.sec = d.amap_security || '';
    const meta = $('geoMeta');
    if (meta) {
      meta.textContent = (d.countries || 0) + ' 个国家 / 地区 · ' +
        (d.plotted || 0) + ' 个客户' +
        (d.unknown ? ' · ' + d.unknown + ' 个国家待补充' : '');
    }
    if (($('geoMode') || {}).value === 'list') return renderGeoList(d);
    if (($('geoMode') || {}).value === 'earth' && window.renderEarth) return renderEarth();
    return renderGeoMap(d);
  } catch (e) {
    box.innerHTML = '<div class="hint">客户分布统计失败：' + esc(e.message || e) + '</div>';
  }
}

function renderGeoList(d, note) {
  const box = $('geoBox');
  if (!box) return;
  const items = (d && d.items) || [];
  if (!items.length) {
    box.innerHTML = '<div class="hint">还没有可用于统计的客户。' +
      '客户档案里填了「国家 / 地区」后，这里会自动出现分布。</div>';
    return;
  }
  const max = Math.max.apply(null, items.map(x => x.count).concat([1]));
  const rows = items.map(x => {
    const w = Math.max(4, Math.round(x.count / max * 100));
    return '<div class="geo-row" data-geo="' + esc(x.country) + '">' +
      '<span class="geo-c">' + esc(x.country) + '</span>' +
      '<span class="geo-bar"><i style="width:' + w + '%"></i></span>' +
      '<span class="geo-n">' + x.count + '</span></div>';
  }).join('');
  const unk = (d && d.unknown)
    ? '<div class="hint" style="margin-top:8px">另有 ' + d.unknown +
      ' 个客户的国家填写不规范（如 ' +
      esc((d.unknown_samples || []).slice(0, 3).join('、') || '空值') +
      '），未计入统计。建议在客户档案里补全国家。</div>' : '';
  box.innerHTML = (note || '') + '<div class="geo-list">' + rows + '</div>' + unk;
  box.querySelectorAll('[data-geo]').forEach(el => {
    el.onclick = () => {
      const kw = el.dataset.geo;
      go('customers');
      const q = $('fQuery');
      if (q) { q.value = kw; loadCustomers(1); }
    };
  });
}

async function renderGeoMap(d) {
  const box = $('geoBox');
  if (!box) return;
  const items = (d && d.items) || [];
  if (!items.length) {
    box.innerHTML = '<div class="hint">还没有可用于统计的客户。</div>';
    return;
  }
  if (!d.amap_key_set) {
    const note = '<div class="geo-nokey">还没有填高德 Key，先按国家清单展示。' +
      '到「系统设置 → 地图（客户分布）」填入 Web 端 JS API Key 就能显示地图。' +
      '<button class="link" data-goto="settings">去填写 →</button></div>';
    return renderGeoList(d, note);
  }
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
    // 地图引擎依赖 Blob URL；没有就老老实实出清单，而不是抛一串报错
    const note = '<div class="geo-nokey">当前运行环境不支持地图渲染（需要浏览器环境）。' +
      '已按国家清单展示。</div>';
    return renderGeoList(d, note);
  }
  box.innerHTML = '<div class="geo-map" id="geoMap"></div>' +
    '<div class="hint" id="geoHint" style="margin-top:6px">地图加载中…</div>';
  const ok = await loadAMap(d.amap_key, d.amap_security);
  if (!ok) {
    const note = '<div class="geo-nokey">高德地图脚本加载失败（可能是网络或 Key 未启用 Web 端 JS API）。' +
      '先按国家清单展示：</div>';
    return renderGeoList(d, note);
  }
  try {
    if (S.geo.map) { S.geo.map.destroy(); S.geo.map = null; }
    S.geo.markers = [];
    const map = new window.AMap.Map('geoMap', {
      zoom: 2, center: [25, 30], viewMode: '2D', resizeEnable: true,
      mapStyle: 'amap://styles/whitesmoke', showLabel: true,
    });
    S.geo.map = map;
    const maxN = Math.max.apply(null, items.map(x => x.count).concat([1]));
    items.forEach(x => {
      const size = 26 + Math.round((x.count / maxN) * 18);
      const content = '<div class="geo-pin" title="' + esc(x.country) + '">' +
        '<span class="geo-pin-n">' + x.count + '</span></div>';
      const marker = new window.AMap.Marker({
        position: [x.lng, x.lat], content: content,
        offset: new window.AMap.Pixel(-size / 2, -size / 2),
        zIndex: 100 + x.count,
      });
      marker.on('click', () => {
        const info = new window.AMap.InfoWindow({
          content: '<div class="geo-info"><b>' + esc(x.country) + '</b>' +
            '<div class="geo-info-n">' + x.count + ' 个客户（A 类 ' + x.a_count + '）</div>' +
            '<div class="geo-info-l">' + (x.names || []).map(n => esc(n)).join('<br>') +
            ((x.names || []).length >= 8 ? '<br>…' : '') + '</div></div>',
          offset: new window.AMap.Pixel(0, -8),
        });
        info.open(map, [x.lng, x.lat]);
      });
      map.add(marker);
      S.geo.markers.push(marker);
    });
    let nShips = 0;
    try { nShips = await drawGeoRoutes(map); } catch (e) { /* 航线画不出不影响客户分布 */ }
    map.setFitView(S.geo.markers, false, [40, 40, 40, 40]);
    const hint = $('geoHint');
    if (hint) {
      hint.textContent = '共 ' + d.countries + ' 个国家 / 地区，' + d.plotted +
        ' 个客户' + (nShips ? '，' + nShips + ' 票提单的航线' : '') + '；点气泡看客户名单，点船看提单，滚轮缩放。' +
        (d.unknown ? '（' + d.unknown + ' 个客户国家待补充，未上图）' : '');
    }
  } catch (e) {
    box.innerHTML = '<div class="geo-nokey">地图渲染失败：' + esc(e.message || e) +
      '。先按国家清单展示：</div>';
    renderGeoList(d);
  }
}

/* v6.1：平面地图上也画提单航线（和地球同一份数据，到港的绿色） */
async function drawGeoRoutes(map) {
  const r = await api('/api/track/routes');
  const ships = (r && r.ships) || [];
  let filter = 'all'; try { filter = localStorage.getItem('td_trk_filter') || 'all'; } catch (e) { /* 忽略 */ }
  const A = window.AMap, ll = (pts) => pts.map(p => [p[1], p[0]]);
  let n = 0;
  ships.forEach(s => {
    if (filter === 'sailing' && s.status === 'arrived') return;
    const arrived = s.status === 'arrived', tone = arrived ? '#1a7f4b' : s.late ? '#d70015' : '#c9510c';
    const add = (o) => { const l = new A.Polyline(o); map.add(l); S.geo.markers.push(l); };
    if (s.done && s.done.length > 1) add({ path: ll(s.done), strokeColor: tone, strokeWeight: arrived ? 2 : 3, strokeOpacity: arrived ? .55 : .95 });
    if (!arrived && s.rest && s.rest.length > 1) add({ path: ll(s.rest), strokeColor: tone, strokeWeight: 2, strokeOpacity: .7, strokeStyle: 'dashed', strokeDasharray: [8, 6] });
    if (s.track && s.track.length > 1) add({ path: ll(s.track), strokeColor: '#0071e3', strokeWeight: 3, strokeOpacity: .9 });
    if (!s.pos) return;
    const m = new A.Marker({ position: [s.pos[1], s.pos[0]], offset: new A.Pixel(-7, -7), zIndex: 300,
      content: '<div class="geo-ship' + (arrived ? ' done' : s.late ? ' late' : '') + '" title="' + esc((s.vessel || s.bl_no) + ' · ' + (s.customer || '')) + '"></div>' });
    m.on('click', () => {
      const info = new A.InfoWindow({ offset: new A.Pixel(0, -8), content: '<div class="geo-info"><b>' + esc((s.vessel || '船名未填') + ' ' + (s.voyage || '')) + '</b>' +
        '<div class="geo-info-n">' + esc(s.bl_no || '') + ' · ' + esc(s.customer || '未关联客户') + '</div>' +
        '<div class="geo-info-l">' + esc((s.origin || '?') + ' → ' + (s.dest || '?')) + '<br>' +
        (arrived ? esc((s.arrived_at || '').slice(0, 10)) + ' 已到港' : '预计 ' + esc(s.eta || '—') + ' 到港') + '</div>' +
        '<button class="link" onclick="tdShowShip(' + s.id + ')">在地球上看详情</button></div>' });
      info.open(map, [s.pos[1], s.pos[0]]);
    });
    map.add(m); S.geo.markers.push(m); n++;
  });
  return n;
}

/* 设置：高德 Key */
async function saveMapCfg() {
  try {
    const r = await api('/api/settings', { map: {
      amap_key: ($('sAmapKey') || {}).value ? $('sAmapKey').value.trim() : '',
      amap_security: ($('sAmapSec') || {}).value ? $('sAmapSec').value.trim() : '',
    }});
    toast(r.message || (r.ok ? '已保存' : '保存失败'), !r.ok);
    if (r.ok) { S.geo.map = null; loadGeo(); }
  } catch (e) { showError(e); }
}

(function initGeo() {
  if (!$('geoBox')) return;
  const btn = $('btnGeoReload');
  if (btn) btn.onclick = () => { S.geo.markers = []; loadGeo(); };
  const mode = $('geoMode');
  if (mode) {
    // v6.1：记住上次选的显示方式，下次打开还是它
    try { const m = localStorage.getItem('td_geo_mode'); if (m && mode.querySelector('option[value="' + m + '"]')) mode.value = m; } catch (e) { /* 无痕模式 */ }
    mode.onchange = () => { try { localStorage.setItem('td_geo_mode', mode.value); } catch (e) { /* 忽略 */ } loadGeo(); };
  }
  const arc = $('btnBlArchive');
  if (arc) arc.onclick = () => window.tdBlArchive && window.tdBlArchive();
  const save = $('btnSaveMap');
  if (save) save.onclick = saveMapCfg;
  // 设置页回填
  const oldLoad = typeof loadSettings === 'function' ? loadSettings : null;
})();

/* ============================================================
   P7 · 右键菜单（列表 / 客户卡片 / 附件 / 收款行）
   ------------------------------------------------------------
   为什么要有：列表里的高频动作（预览、复制邮箱、归档、清理重复）
   原来要么藏在详情页、要么根本没有。右键是 B 端用户的肌肉记忆，
   把动作放上去，一次点击就能省掉「打开 → 找按钮 → 返回」三步。

   约定：
   - 菜单项 {label, run, disabled, danger, hint, sep}
   - 键盘可达：↑↓ 选择、Enter 执行、Esc 关闭；Shift+F10 / 菜单键可唤起
   - 打开即定位在指针处，越界自动翻转，绝不超出视口
   ============================================================ */
const CTX_REG = [];
let ctxEl = null, ctxItems = [], ctxIdx = -1, ctxAt = null;

function ctxRegister(selector, build) { CTX_REG.push({ selector, build }); }

function ctxCopy(text, label) {
  const v = String(text || '').trim();
  if (!v || v === '—') return toast('没有可复制的内容', true);
  const done = () => toast('已复制' + (label ? '：' + label : ''));
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(v).then(done).catch(() => ctxCopyFallback(v, done));
  } else ctxCopyFallback(v, done);
}

function ctxCopyFallback(v, done) {
  try {
    const ta = document.createElement('textarea');
    ta.value = v;
    ta.style.cssText = 'position:fixed;left:-9999px;top:0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    done();
  } catch (e) { toast('复制失败，请手动选择文本', true); }
}

function ctxClose() {
  if (ctxEl) { ctxEl.remove(); ctxEl = null; }
  ctxItems = []; ctxIdx = -1; ctxAt = null;
}

function ctxOpen(x, y, items, title) {
  ctxClose();
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  const el = document.createElement('div');
  el.className = 'ctx';
  el.setAttribute('role', 'menu');
  el.tabIndex = -1;
  let html = title ? '<div class="ctx-title">' + esc(cut(title, 40)) + '</div>' : '';
  html += list.map((it, i) => {
    if (it.sep) return '<div class="ctx-sep" role="separator"></div>';
    return '<button type="button" class="ctx-item' + (it.danger ? ' danger' : '') +
      '" role="menuitem" data-ctxi="' + i + '"' + (it.disabled ? ' disabled' : '') + '>' +
      '<span class="ctx-ic">' + (it.icon || '') + '</span>' +
      '<span class="ctx-label">' + esc(it.label) + '</span>' +
      (it.hint ? '<span class="ctx-hint">' + esc(it.hint) + '</span>' : '') +
      '</button>';
  }).join('');
  el.innerHTML = html;
  document.body.appendChild(el);
  // 菜单项用 click 触发：点中「在菜单内」不会被全局的「点空白处关闭」拦下
  el.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-ctxi]');
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    ctxRun(+b.dataset.ctxi);
  });
  const r = el.getBoundingClientRect();
  const vw = window.innerWidth, vh = window.innerHeight;
  el.style.left = Math.max(6, Math.min(x, vw - r.width - 8)) + 'px';
  el.style.top = Math.max(6, Math.min(y, vh - r.height - 8)) + 'px';
  el.style.visibility = 'visible';
  ctxEl = el; ctxItems = list; ctxAt = { x, y }; ctxIdx = -1;
  el.focus();
}

function ctxMove(step) {
  if (!ctxEl) return;
  const idxs = ctxItems.map((it, i) => (it.sep || it.disabled ? -1 : i)).filter(i => i >= 0);
  if (!idxs.length) return;
  const pos = idxs.indexOf(ctxIdx);
  const next = pos < 0 ? (step > 0 ? idxs[0] : idxs[idxs.length - 1])
    : idxs[(pos + step + idxs.length) % idxs.length];
  ctxIdx = next;
  ctxEl.querySelectorAll('.ctx-item').forEach(b =>
    b.classList.toggle('on', +b.dataset.ctxi === next));
  const cur = ctxEl.querySelector('.ctx-item.on');
  if (cur && cur.focus) cur.focus();
}

function ctxRun(i) {
  const it = ctxItems[i];
  if (!it || it.sep || it.disabled) return;
  const run = it.run;
  const keep = it.keep;
  if (!keep) ctxClose();
  try { run && run(); } catch (e) { showError && showError(e); }
}

document.addEventListener('contextmenu', e => {
  if (e.target.closest && e.target.closest('.ctx')) return;
  for (const reg of CTX_REG) {
    const el = e.target.closest && e.target.closest(reg.selector);
    if (!el) continue;
    const m = reg.build(el);
    if (!m || !m.items || !m.items.length) continue;
    e.preventDefault();
    ctxOpen(e.clientX, e.clientY, m.items, m.title);
    return;
  }
  ctxClose();
}, true);

document.addEventListener('keydown', e => {
  if (!ctxEl) return;
  if (e.key === 'Escape') { ctxClose(); e.preventDefault(); }
  else if (e.key === 'ArrowDown') { ctxMove(1); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { ctxMove(-1); e.preventDefault(); }
  else if (e.key === 'Enter') {
    if (ctxIdx >= 0) { ctxRun(ctxIdx); e.preventDefault(); }
  }
});

document.addEventListener('mousedown', e => {
  if (ctxEl && !e.target.closest('.ctx')) ctxClose();
}, true);
window.addEventListener('blur', ctxClose);
document.addEventListener('scroll', () => ctxClose(), true);

/* Shift+F10 / 菜单键：键盘用户也能唤起右键菜单 */
document.addEventListener('keydown', e => {
  if (!(e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10'))) return;
  for (const reg of CTX_REG) {
    const el = document.activeElement && document.activeElement.closest
      && document.activeElement.closest(reg.selector);
    if (!el) continue;
    const m = reg.build(el);
    if (!m) continue;
    const r = el.getBoundingClientRect();
    ctxOpen(r.left + Math.min(60, r.width / 2), r.top + Math.min(24, r.height / 2),
      m.items, m.title);
    e.preventDefault();
    return;
  }
});

/* ---------------- 从行 DOM 里取客户信息（不额外请求） ----------------
   不按下标取列：列的顺序/数量会随「列设置」变化（v4.7 的教训），
   改成按语义找——公司名在 .cell-main / .kc-name，邮箱找含 @ 的单元格。 */
function custRowInfo(el) {
  const pick = sel => {
    const n = el.querySelector(sel);
    return n ? n.textContent.trim() : '';
  };
  let name = pick('.cell-main') || pick('.kc-name') || pick('.del-name');
  let email = '';
  const tds = el.querySelectorAll ? el.querySelectorAll('td') : [];
  for (const td of tds) {
    const t = td.textContent.trim();
    if (!email && t.indexOf('@') > 0 && t.indexOf(' ') < 0) email = t;
  }
  if (!name && tds.length) name = tds[0].textContent.trim();
  if (email === '—') email = '';
  return { id: +el.dataset.cust, name: name, email: email, country: '' };
}

ctxRegister('tr[data-cust], .kanban-card[data-cust]', el => {
  const c = custRowInfo(el);
  return {
    title: c.name || ('客户 #' + c.id),
    items: [
      { label: '打开客户 360', icon: '↗', run: () => openCustomer(c.id) },
      { label: '复制公司名', icon: '⧉', run: () => ctxCopy(c.name, c.name) },
      { label: '复制邮箱', icon: '⧉', disabled: !c.email || c.email === '—',
        run: () => ctxCopy(c.email, c.email) },
      { sep: 1 },
      { label: '查看该客户的询盘', icon: '✉', run: () => openCustomer(c.id) },
      { label: '合并到其他客户…', icon: '⇄',
        run: () => openMergePicker(c.id, c.name) },
      { label: '扫描重复 / 无效客户…', icon: '⌕', run: () => openCleanup() },
      { sep: 1 },
      { label: '归档该客户（可在回收站恢复）', icon: '⌫', danger: true,
        run: () => custArchive([c.id], 'manual') }
    ]
  };
});

ctxRegister('[data-pv]', el => {
  const id = +el.dataset.pv;
  const kind = el.dataset.pvKind || 'attachment';
  const name = el.dataset.pvName || '';
  return {
    title: name || ('附件 #' + id),
    items: [
      { label: '预览', icon: '◱', run: () => openPreview({ id, kind, name }) },
      { label: '下载原件', icon: '↓',
        run: () => { window.location = '/api/file/' + id + '?kind=' + encodeURIComponent(kind); } },
      { label: '用本机程序打开', icon: '↗',
        run: () => ctxOpenLocal(kind, id) },
      { sep: 1 },
      { label: '复制文件名', icon: '⧉', run: () => ctxCopy(name, name) },
      { label: '复制下载链接', icon: '⧉',
        run: () => ctxCopy(location.origin + '/api/file/' + id + '?kind=' +
          encodeURIComponent(kind), '链接') }
    ]
  };
});

ctxRegister('tr[data-rcpt]', el => {
  const id = +el.dataset.rcpt;
  const amt = el.dataset.amt || '';
  const date = el.dataset.date || '';
  const ref = el.dataset.ref || '';
  return {
    title: '收款 ' + (date || '') + ' ' + (amt ? money(+amt) : ''),
    items: [
      { label: '复制金额', icon: '⧉', run: () => ctxCopy(amt, amt) },
      { label: '复制流水号', icon: '⧉', disabled: !ref, run: () => ctxCopy(ref, ref) },
      { label: '复制「日期 + 金额」', icon: '⧉',
        run: () => ctxCopy((date || '') + '\t' + (amt || ''), '日期与金额') },
      { sep: 1 },
      { label: '删除该收款（可恢复）', icon: '⌫', danger: true,
        run: () => payDeleteRow('receipt', id) }
    ]
  };
});

async function ctxOpenLocal(kind, id) {
  try {
    const d = await api('/api/file/open', { kind, id });
    toast(d.ok ? (d.message || '已打开') : (d.message || '打开失败'), !d.ok);
  } catch (e) { toast('打开失败：' + (e.message || e), true); }
}

/* ============================================================
   客户清理：扫描 → 影响面 → 确认 → 软删除
   ------------------------------------------------------------
   防误删靠四件事，缺一不可：
     1) 只读扫描，先把「为什么可疑」摆出来
     2) 删除前必须看影响面（挂了多少询盘/合同/文档）
     3) 超过 5 条必须手打「删除」两个字
     4) 全部走软删除，回收站一键恢复
   ============================================================ */
async function custArchive(ids, reason, reassign, onDone) {
  ids = (ids || []).map(Number).filter(Boolean);
  if (!ids.length) return toast('没有选中客户', true);
  let p;
  try { p = await api('/api/customer/cleanup', { action: 'preview', ids }); }
  catch (e) { return showError(e); }
  if (!p.ok) return toast(p.message || '无法预览影响面', true);
  if (!p.items.length) return toast('选中的客户已不存在', true);

  closePickerMask();
  const mask = document.createElement('div');
  mask.className = 'picker-mask';
  mask.id = 'cleanMask';
  mask.innerHTML =
    '<div class="picker picker-sm" role="dialog" aria-modal="true" aria-label="确认删除客户">' +
      '<div class="picker-head"><h2>归档 ' + p.count + ' 个客户档案？</h2>' +
        '<button type="button" class="icon-btn" data-close aria-label="关闭">✕</button></div>' +
      '<div class="picker-body">' +
        '<div class="del-sum">' +
          '<span>关联询盘 <b>' + p.total.inquiries + '</b></span>' +
          '<span>合同 <b>' + p.total.contracts + '</b></span>' +
          '<span>文档 <b>' + p.total.documents + '</b></span>' +
          '<span>待办 <b>' + p.total.todos + '</b></span>' +
        '</div>' +
        '<div class="del-list">' + p.items.slice(0, 12).map(x =>
          '<div class="del-row"><span class="del-name">' + esc(x.name) + '</span>' +
          '<span class="hint">' + (x.empty ? '空档案' : '询盘 ' + x.impact.inquiries +
            ' · 合同 ' + x.impact.contracts) + '</span></div>').join('') +
          (p.items.length > 12 ? '<div class="hint">…另有 ' + (p.items.length - 12) + ' 个</div>' : '') +
        '</div>' +
        '<p class="hint">' + esc(p.note || '') + '</p>' +
        (p.need_strong_confirm
          ? '<label class="field"><span>这一步影响 ' + p.count + ' 个客户，请输入「删除」确认</span>' +
            '<input class="input" id="delType" placeholder="删除" autocomplete="off"></label>'
          : '<label class="check"><input type="checkbox" id="delOk"> 我确认归档这些客户档案</label>') +
        '<div class="picker-foot">' +
          '<button class="btn btn-sm" type="button" data-close>取消</button>' +
          '<button class="btn btn-sm btn-danger" type="button" id="delGo" disabled>确认归档</button>' +
        '</div>' +
      '</div>' +
    '</div>';
  document.body.appendChild(mask);
  const go = $('delGo');
  const typed = $('delType');
  const check = $('delOk');
  const sync = () => {
    go.disabled = typed ? typed.value.trim() !== '删除' : !(check && check.checked);
  };
  if (typed) typed.oninput = sync; else if (check) check.onchange = sync;
  mask.querySelectorAll('[data-close]').forEach(b => b.onclick = closePickerMask);
  mask.onclick = e => { if (e.target === mask) closePickerMask(); };
  go.onclick = async () => {
    go.disabled = true;
    go.textContent = '正在归档…';
    try {
      const r = await api('/api/customer/cleanup', {
        action: 'delete', ids, reason: reason || 'manual',
        reassign_to: reassign || 0, confirm: true });
      if (!r.ok) { toast(r.message || '归档失败', true); go.disabled = false; go.textContent = '确认归档'; return; }
      closePickerMask();
      toast(r.message || '已归档');
      if (typeof onDone === 'function') onDone(r);
      await loadCustomers();
      if (typeof loadPipeline === 'function') loadPipeline();
      if (typeof loadTrashCount === 'function') loadTrashCount();
      if (typeof undoToast === 'function' && (r.deleted || []).length === 1) {
        undoToast('已归档「' + r.deleted[0].name + '」', { kind: 'customer', id: r.deleted[0].id },
          async () => { await loadCustomers(); if (typeof loadTrashCount === 'function') loadTrashCount(); });
      }
    } catch (e) {
      toast('归档失败：' + (e.message || e), true);
      go.disabled = false; go.textContent = '确认归档';
    }
  };
  setTimeout(() => (typed || check || go).focus(), 60);
}

function closePickerMask() {
  const m = $('cleanMask');
  if (m) m.remove();
}

async function openCleanup() {
  let d;
  try { d = await api('/api/customer/cleanup', { action: 'scan' }); }
  catch (e) { return showError(e); }
  if (!d.ok) return toast(d.message || '扫描失败', true);
  const groups = d.groups || [];
  const total = groups.reduce((a, g) => a + g.items.length, 0);
  const mask = document.createElement('div');
  mask.className = 'picker-mask';
  mask.id = 'cleanScanMask';
  const badge = { empty: 'tag neutral', no_contact: 'tag warn',
    dup_name: 'tag danger', dup_email: 'tag danger', dup_domain: 'tag warn' };
  mask.innerHTML =
    '<div class="picker picker-lg" role="dialog" aria-modal="true" aria-label="客户清理">' +
      '<div class="picker-head"><h2>客户清理 · 扫描出 ' + total + ' 个可疑档案</h2>' +
        '<button type="button" class="icon-btn" data-close aria-label="关闭">✕</button></div>' +
      '<div class="picker-body">' +
        '<p class="hint">扫描 <b>' + d.scanned + '</b> 个客户，只读不改。' +
        '「空档案」可安全清理；重复档案建议先<b>合并</b>再决定是否删除。</p>' +
        (groups.length ? groups.map((g, gi) =>
          '<div class="clean-group"><div class="clean-head">' +
            '<span class="' + (badge[g.kind] || 'tag neutral') + '">' +
              esc(g.reason) + '</span>' +
            '<span class="hint">' + g.items.length + ' 个' +
              (g.key ? ' · ' + esc(g.key) : '') + '</span>' +
            (g.kind === 'empty' || g.kind === 'no_contact'
              ? '<button class="btn btn-sm" type="button" data-cleanall="' + gi + '">全选本组</button>' : '') +
          '</div>' +
          '<div class="clean-list">' + g.items.slice(0, 30).map(x =>
            '<label class="clean-item"><input type="checkbox" data-cid="' + x.id +
              '" data-ck="' + g.kind + '"> <span>' + esc(x.name || ('#' + x.id)) + '</span>' +
            '<span class="hint">' + esc(x.email || x.country || '') +
              (x.inquiry_count ? ' · 询盘 ' + x.inquiry_count : '') + '</span></label>').join('') +
            (g.items.length > 30 ? '<div class="hint">…另有 ' + (g.items.length - 30) + ' 个</div>' : '') +
          '</div></div>').join('')
          : '<div class="empty">没有发现可疑档案</div>') +
        '<div class="picker-foot">' +
          '<span class="hint" id="cleanPicked">已选 0 个</span>' +
          '<button class="btn btn-sm" type="button" data-close>关闭</button>' +
          '<button class="btn btn-sm btn-danger" type="button" id="cleanGo" disabled>清理选中项</button>' +
        '</div>' +
      '</div>' +
    '</div>';
  document.body.appendChild(mask);
  mask.querySelectorAll('[data-close]').forEach(b => b.onclick = () => mask.remove());
  mask.onclick = e => { if (e.target === mask) mask.remove(); };
  const go = $('cleanGo');
  const sync = () => {
    const n = mask.querySelectorAll('[data-cid]:checked').length;
    $('cleanPicked').textContent = '已选 ' + n + ' 个';
    go.disabled = !n;
    go.textContent = n ? '清理 ' + n + ' 个客户' : '清理选中项';
  };
  mask.addEventListener('change', sync);
  mask.querySelectorAll('[data-cleanall]').forEach(b => b.onclick = () => {
    const g = groups[+b.dataset.cleanall];
    g.items.forEach(x => {
      const cb = mask.querySelector('[data-cid="' + x.id + '"]');
      if (cb) cb.checked = true;
    });
    sync();
  });
  go.onclick = () => {
    const ids = [...mask.querySelectorAll('[data-cid]:checked')].map(x => +x.dataset.cid);
    const kinds = new Set([...mask.querySelectorAll('[data-cid]:checked')].map(x => x.dataset.ck));
    const reason = kinds.size === 1 ? [...kinds][0] === 'no_contact' ? 'invalid' : [...kinds][0] : 'duplicate';
    mask.remove();
    custArchive(ids, reason === 'dup_name' || reason === 'dup_email' || reason === 'dup_domain'
      ? 'duplicate' : (reason === 'empty' ? 'empty' : reason));
  };
}

/* 收款行删除（供右键菜单复用） */
async function payDeleteRow(kind, id) {
  try {
    const r = await api('/api/payments/delete', { kind, id: +id });
    if (!r.ok) return toast(r.message, true);
    if (typeof loadPaymentDetail === 'function' && S.payId) await loadPaymentDetail(S.payId);
    if (typeof loadTrashCount === 'function') loadTrashCount();
    if (typeof undoToast === 'function') {
      undoToast('已移入回收站', { kind, id: +id }, async () => {
        if (typeof loadPaymentDetail === 'function' && S.payId) await loadPaymentDetail(S.payId);
        if (typeof loadTrashCount === 'function') loadTrashCount();
      });
    }
  } catch (e) { showError(e); }
}

/* 客户页签上的「清理客户」入口 */
(function initCleanupEntry() {
  const b = $('btnCustClean');
  if (b) b.onclick = () => openCleanup();
})();

/* ============================================================
   P8 · 存储位置（极空间 / 共享盘）
   ------------------------------------------------------------
   只做三件事：看清当前存在哪、验证能不能写、把老文件搬过去。
   刻意不做「一键切换数据库位置」——SQLite 放网络盘会坏库。
   ============================================================ */
async function loadStorage() {
  const box = $('stStorageInfo');
  if (!box) return;
  try {
    const d = await api('/api/storage');
    $('stRoot').value = d.configured || '';
    $('stStorageState').textContent = d.is_external ? '文件在外部存储' : '文件在本机 data/';
    const rows = [];
    rows.push('<div class="st-row"><span>当前文件根目录</span><b class="st-mono">' +
      esc(d.root) + '</b></div>');
    rows.push('<div class="st-row"><span>数据库（固定本机）</span><b class="st-mono">' +
      esc(d.db_path) + '</b></div>');
    rows.push('<div class="st-row"><span>可写</span><b>' +
      (d.writable ? '<span class="tag success">正常</span>' : '<span class="tag danger">不可写</span>') +
      (d.free_gb != null ? ' · 剩余 ' + d.free_gb + ' GB' : '') + '</b></div>');
    Object.entries(d.dirs || {}).forEach(([k, v]) => {
      const label = { attachments: '邮件附件', eml: '邮件原件', documents: '资料库文档',
        payment_imports: '收款回单原件', project_docs: '项目文档' }[k] || k;
      rows.push('<div class="st-row"><span>' + label + '</span><b>' +
        (v.files || 0) + ' 个 · ' + (v.size_mb || 0) + ' MB</b></div>');
    });
    if (d.note) rows.push('<div class="st-note">' + esc(d.note) + '</div>');
    box.innerHTML = rows.join('');
  } catch (e) { box.innerHTML = '<div class="hint">读取存储状态失败：' + esc(e.message || e) + '</div>'; }
}

(function initStorage() {
  const t = $('btnStTest');
  if (!t) return;
  t.onclick = async () => {
    const root = $('stRoot').value.trim();
    if (!root) return toast('请先填写路径', true);
    t.disabled = true; t.textContent = '测试中…';
    try {
      const r = await api('/api/storage/test', { root });
      toast(r.message || (r.ok ? '写入正常' : '写入失败'), !r.ok);
    } catch (e) { toast('测试失败：' + (e.message || e), true); }
    t.disabled = false; t.textContent = '测试写入';
  };
  $('btnStSave').onclick = async () => {
    const root = $('stRoot').value.trim();
    try {
      const r = await api('/api/storage/save', { root });
      toast(r.message || (r.ok ? '已保存' : '保存失败'), !r.ok);
      if (r.ok) loadStorage();
    } catch (e) { toast('保存失败：' + (e.message || e), true); }
  };
  $('btnStMigrate').onclick = async () => {
    if (!(await tdConfirm('把现有附件/文档复制到当前存储根目录？\n数据库不迁移；建议先做一次备份。', { title: '迁移附件与文档' }))) return;
    const b = $('btnStMigrate');
    b.disabled = true; b.textContent = '迁移中…';
    try {
      const r = await api('/api/storage/migrate', { confirm: true });
      toast(r.message || (r.ok ? '迁移完成' : '迁移失败'), !r.ok);
      loadStorage();
    } catch (e) { toast('迁移失败：' + (e.message || e), true); }
    b.disabled = false; b.textContent = '把现有文件迁过去';
  };
  $('btnStLocal').onclick = async () => {
    if (!(await tdConfirm('改回本机 data/ 存储？已迁到共享盘的文件不会自动搬回来。', { title: '改回本机存储', danger: true }))) return;
    try {
      const r = await api('/api/storage/save', { root: '' });
      toast(r.message || '已改回本机', !r.ok);
      loadStorage();
    } catch (e) { toast('保存失败：' + (e.message || e), true); }
  };
  const view = document.getElementById('view-settings');
  if (view) {
    const obs = new MutationObserver(() => {
      if (view.classList.contains('active')) loadStorage();
    });
    obs.observe(view, { attributes: true, attributeFilter: ['class'] });
  }
})();
