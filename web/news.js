/* 外贸工作台 v7.1：国内外主流全媒体 RSS 聚合、滑动胶囊导航与站内沉浸阅读器 */
(function () {
  'use strict';

  const CAT_LABELS = {
    all: '全部频道',
    politics: '时政要闻',
    trade: '外贸出海',
    finance: '财经商业',
    tech: '前沿科技',
    sales: '销售实战',
    management: '企业管理',
    podcast: '国外播客',
    video: '热点视频',
    x_hot: 'X 热点',
    bookmarked: '已收藏',
  };

  function platformTag(it) {
    if (it.platform === 'youtube') return '<span class="tag red">YouTube</span>';
    if (it.platform === 'podcast') return '<span class="tag orange">播客</span>';
    if (it.platform === 'x') return '<span class="tag neutral">X 热点</span>';
    return '';
  }

  function mediaCtaLabel(it) {
    if (it.media_type === 'video') return '观看视频 →';
    if (it.media_type === 'podcast') return '收听播客 →';
    if (it.media_type === 'social' || it.platform === 'x') return '查看热议 →';
    return it.has_full ? '站内全文 →' : '提取正文 →';
  }

  let state = {
    cat: 'all',
    region: '',
    q: '',
    items: [],
    ticker: [],
    counts: {},
    meta: {},
    marqueePaused: false,
    readerOpenId: 0,
    fullscreen: false,
    viewLang: 'orig',
    aiCache: {},
    fontSize: localStorage.getItem('td_reader_size') || 'md',
    gliderRect: null,
    listExpanded: false,
    revealedOnce: false,
  };

  function renderWorkflowBar() {
    // 首页已升级为三幕式晨间焦点指挥舱与吸顶叙事栏，若无旧锚点则跳过
    if (!$('tdWorkflowBar')) return;
  }

  function renderTicker() {
    const host = $('tdNewsTicker');
    if (!host) return;
    const list = state.ticker || [];
    if (!list.length) {
      host.innerHTML = '';
      return;
    }
    const itemsHtml = list.map((it) =>
      '<button type="button" class="v7-mq-item" data-mq-id="' + it.id + '">' +
        '<span class="tag ' + (it.is_live ? 'blue' : 'neutral') + '">' + esc(it.category_label || '资讯') + '</span>' +
        '<span>' + esc(it.title) + '</span>' +
      '</button>'
    ).join('');
    host.innerHTML =
      '<div class="v7-marquee-bar' + (state.marqueePaused ? ' paused' : '') + '">' +
        '<div class="v7-mq-badge">' + (state.meta.mode === 'live' ? '全球快讯' : '精选资讯') + '</div>' +
        '<div class="v7-mq-viewport"><div class="v7-mq-track">' + itemsHtml + itemsHtml + '</div></div>' +
        '<button type="button" class="v7-mq-ctrl" id="btnMqToggle" title="暂停或恢复滚动">' +
          (state.marqueePaused ? '继续' : '暂停') +
        '</button>' +
      '</div>';

    host.onclick = (e) => {
      if (e.target.id === 'btnMqToggle') {
        state.marqueePaused = !state.marqueePaused;
        renderTicker();
        return;
      }
      const b = e.target.closest('[data-mq-id]');
      if (b) openNewsReader(+b.dataset.mqId);
    };
  }

  function positionPillGlider(instant) {
    const bar = $('newsPillBar');
    if (!bar) return;
    const glider = bar.querySelector('.v7-pill-glider');
    const active = bar.querySelector('.v7-pill-btn.on');
    if (!glider || !active) return;
    const nextW = active.offsetWidth;
    const nextX = active.offsetLeft;
    if (!nextW) return;
    const apply = (x, w) => {
      glider.style.width = w + 'px';
      glider.style.transform = 'translateX(' + x + 'px)';
    };
    if (!instant && state.gliderRect && state.gliderRect.w) {
      glider.style.transition = 'none';
      apply(state.gliderRect.x, state.gliderRect.w);
      glider.offsetWidth;
      glider.style.transition = '';
    }
    apply(nextX, nextW);
    state.gliderRect = { x: nextX, w: nextW };
  }

  function renderNewsHub() {
    const box = $('tdNewsHub');
    if (!box) return;
    const m = state.meta || {};
    const modeLabel = m.mode === 'live'
      ? '<span class="tag success">实时全媒体已同步 · ' + (m.sources_ok || 0) + ' 源活跃</span>'
      : '<span class="tag neutral">精选站内全文（点击立即抓取全球实时源）</span>';
    const dailyTag = '<button type="button" class="btn btn-sm" id="btnNewsSchedQuick" title="配置每日定时自动抓取播客/视频/资讯">' +
      (m.daily_enabled !== false
        ? ('每日 ' + esc(m.daily_time || '08:00') + ' 自动抓取' + (m.last_daily_day ? ' · 已同步' : ''))
        : '每日抓取：已暂停') +
      '</button>';

    const topStrip = state.items.slice(0, 6).map((it) => {
      const pTag = platformTag(it);
      const isMedia = it.media_type === 'video' || it.media_type === 'podcast';
      const coverPill = isMedia
        ? '<span class="v7-nc-play-pill">▶ ' + esc(it.duration || (it.media_type === 'video' ? '视频' : '播客')) + '</span>'
        : '';
      const timeMeta = it.duration
        ? (esc(it.duration) + ' · ' + esc((it.published_at || '').slice(5, 16)))
        : ('约 ' + (it.read_minutes || 1) + ' 分钟 · ' + esc((it.published_at || '').slice(5, 16)));
      return '<article class="v7-news-card" data-news-open="' + it.id + '">' +
        (it.cover_image ? '<div class="v7-nc-cover"><img src="' + esc(it.cover_image) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.style.display=\'none\'">' + coverPill + '</div>' : '') +
        '<div class="v7-nc-top"><div style="display:flex;gap:4px;flex-wrap:wrap"><span class="tag ' + (it.is_live ? 'blue' : 'neutral') + '">' + esc(it.category_label) + '</span>' + pTag + '</div>' +
        '<span class="v7-nc-time">' + timeMeta + '</span></div>' +
        '<h3 title="' + esc(it.title) + '">' + esc(it.title) + '</h3>' +
        '<p>' + esc(it.summary) + '</p>' +
        '<div class="v7-nc-foot"><span>' + esc(it.source) + (it.region === 'global' ? ' · 国际' : '') + '</span><b>' + mediaCtaLabel(it) + '</b></div>' +
      '</article>';
    }).join('');

    const makeRow = (it) => {
      const pTag = platformTag(it);
      const subMeta = it.duration
        ? (esc(it.source) + ' · ' + esc((it.published_at || '').slice(0, 16)) + ' · ' + esc(it.duration))
        : (esc(it.source) + ' · ' + esc((it.published_at || '').slice(0, 16)) + ' · 约 ' + (it.read_minutes || 1) + ' 分钟' + (it.has_full ? ' · 正文已就绪' : ''));
      return '<div class="v7-news-row" data-news-id="' + it.id + '">' +
        '<div class="v7-nr-main" data-news-open="' + it.id + '">' +
          '<span class="tag ' + (it.is_live ? 'blue' : 'neutral') + '">' + esc(it.category_label) + '</span>' +
          pTag +
          '<div class="v7-nr-text"><b>' + esc(it.title) + '</b>' +
          '<span class="hint">' + subMeta + '</span></div>' +
          '<div class="v7-nr-acts-inline">' +
            '<button type="button" class="btn btn-sm" data-news-bm="' + it.id + '" data-val="' + (it.bookmarked ? 0 : 1) + '">' + (it.bookmarked ? '已藏' : '收藏') + '</button>' +
            '<span class="v7-nr-arrow">' + mediaCtaLabel(it) + '</span>' +
          '</div>' +
        '</div>' +
      '</div>';
    };

    const showAll = !!state.q || state.items.length <= 4;
    const headRows = (showAll ? state.items : state.items.slice(0, 4)).map(makeRow).join('');
    const tailItems = showAll ? [] : state.items.slice(4);
    const tailHtml = tailItems.length ? (
      '<div class="v7-mask-panel' + (state.listExpanded ? ' open' : '') + '" id="newsMoreMask">' +
        '<div class="v7-mask-inner">' + tailItems.map(makeRow).join('') + '</div>' +
      '</div>' +
      '<button type="button" class="v7-mask-toggle" id="btnNewsMoreToggle" data-rest="' + tailItems.length + '">' +
        (state.listExpanded ? '收起其余 ' + tailItems.length + ' 条报道 ▴' : '展开其余 ' + tailItems.length + ' 条实时报道 ▾') +
      '</button>'
    ) : '';

    const revCls = state.revealedOnce ? 'v7-reveal v7-in' : 'v7-reveal';
    state.revealedOnce = true;

    box.innerHTML =
      '<div class="panel v7-news-panel ' + revCls + '">' +
        '<div class="panel-head">' +
          '<div><h2>国内外主流媒体资讯 · 播客与热点视频 <span class="hint">时政 / 外贸 / 财经 / 科技 / 销售 / 管理 / 国外播客 / YouTube / X 热点</span></h2></div>' +
          '<div class="head-actions">' + modeLabel + dailyTag +
            '<button type="button" class="btn btn-sm" id="btnNewsSources">订阅源与定时计划</button>' +
            '<button type="button" class="btn btn-sm btn-primary" id="btnNewsRefresh">立即刷新实时源</button>' +
          '</div>' +
        '</div>' +
        '<div class="v7-news-subbar">' +
          '<div class="v7-pill-tabs" id="newsPillBar" role="tablist">' +
            '<span class="v7-pill-glider" aria-hidden="true"></span>' +
            Object.keys(CAT_LABELS).map((k) => {
              const cnt = k === 'all' || k === 'bookmarked' ? '' : (state.counts[k] ? ' ' + state.counts[k] : '');
              return '<button type="button" class="v7-pill-btn' + (state.cat === k ? ' on' : '') + '" data-news-cat="' + k + '">' + esc(CAT_LABELS[k] + cnt) + '</button>';
            }).join('') +
          '</div>' +
          '<div class="v7-news-search">' +
            '<div class="v7-region-group">' +
              [['', '全部'], ['cn', '国内中文'], ['global', '国际媒体']].map(([rk, rl]) =>
                '<button type="button" class="btn btn-sm' + (state.region === rk ? ' btn-primary' : '') + '" data-news-reg="' + rk + '">' + rl + '</button>'
              ).join('') +
            '</div>' +
            '<input type="search" class="input" id="newsSearchInput" value="' + esc(state.q) + '" placeholder="搜时政、财经、AI、销售…">' +
            '<button type="button" class="btn btn-sm" id="btnNewsSearch">筛选</button>' +
          '</div>' +
        '</div>' +
        (state.items.length ? (
          '<div class="v7-hscroll-wrap" id="newsHScroll">' +
            '<div class="v7-hscroll-head"><span>精选头条横向浏览（点击直接在站内打开全文）</span><div><button type="button" class="btn btn-sm" data-hdir="prev" aria-label="向左滚动">‹</button> <button type="button" class="btn btn-sm" data-hdir="next" aria-label="向右滚动">›</button></div></div>' +
            '<div class="v7-hscroll-track">' + topStrip + '</div>' +
          '</div>' +
          '<div class="v7-news-list">' + headRows + tailHtml + '</div>'
        ) : '<div class="td-empty"><b>当前筛选条件下暂无新闻</b>可切换频道或点击「立即刷新实时源」抓取最新报道。</div>') +
      '</div>';

    requestAnimationFrame(() => positionPillGlider(false));
    if (window.TDFramework) {
      window.TDFramework.wireHScroll($('newsHScroll'));
      window.TDFramework.observeReveals(box);
    }
  }

  async function openNewsReader(id, forceRefetch) {
    state.readerOpenId = id;
    const item = state.items.find((x) => x.id === id) || state.ticker.find((x) => x.id === id) || {};
    const drawer = $('drawer');
    if (drawer) {
      drawer.classList.remove('v7-drawer-wide');
      drawer.classList.add('v7-reader-wide');
    }
    $('drawerTitle').textContent = (item.category_label ? item.category_label + ' · ' : '') + (item.source || '站内全文阅读');
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML =
      '<div class="v7-read-progress-wrap">' +
        '<div class="v7-read-progress-track"><div class="v7-read-progress" id="rdProgress"></div></div>' +
        '<div class="v7-reader-bar"><span class="hint">正在为您提取完整新闻正文并排版…</span></div>' +
      '</div>' +
      '<div class="v7-article-wrap">' +
        '<h2 class="v7-article-title">' + esc(item.title || '加载中…') + '</h2>' +
        '<div style="margin-top:18px">' +
          '<div class="v7-skel-line" style="width:92%"></div>' +
          '<div class="v7-skel-line" style="width:100%"></div>' +
          '<div class="v7-skel-line" style="width:86%"></div>' +
          '<div class="v7-skel-line" style="width:95%"></div>' +
          '<div class="v7-skel-line" style="width:68%"></div>' +
        '</div>' +
      '</div>';
    drawer.classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');

    try {
      const qs = '/api/news/article?id=' + id + (forceRefetch ? '&force=1' : '');
      const d = await api(qs);
      if (!d || !d.ok) {
        renderReaderFallback(id, item, (d && d.message) || '文章数据加载失败');
        return;
      }
      if (state.readerOpenId !== id) return;
      const art = d.article;
      if ((art.ai_summary_list && art.ai_summary_list.length) || art.translated_html) {
        state.aiCache[art.id] = {
          bullets: art.ai_summary_list || [],
          translated_html: art.translated_html || '',
          loading: false,
          err: '',
        };
      }
      state.viewLang = (state.aiCache[art.id] && state.aiCache[art.id].translated_html && art.lang === 'en') ? 'zh' : 'orig';
      renderArticleContent(art);
    } catch (e) {
      if (state.readerOpenId !== id) return;
      renderReaderFallback(id, item, e && e.message ? e.message : String(e));
    }
  }

  function renderReaderFallback(id, item, errMsg) {
    const bodyEl = $('drawerBody');
    if (!bodyEl) return;
    const ytMatch = (art.media_type === 'video' && art.media_url)
      ? art.media_url.match(/^https:\/\/www\.(?:youtube-nocookie|youtube)\.com\/embed\/([A-Za-z0-9_-]{6,20})/)
      : null;
    const ytVid = ytMatch ? ytMatch[1] : '';
    const ytEmbedStd = ytVid ? ('https://www.youtube.com/embed/' + ytVid + '?rel=0&modestbranding=1') : '';
    const ytEmbedNocookie = ytVid ? ('https://www.youtube-nocookie.com/embed/' + ytVid + '?rel=0&modestbranding=1') : '';
    const ytWatchUrl = (art.url && /^https?:\/\//i.test(art.url)) ? art.url : (ytVid ? ('https://www.youtube.com/watch?v=' + ytVid) : '');
    const ytHtml = ytVid
      ? '<div class="v7-media-embed"><iframe id="rdYtFrame" src="' + esc(ytEmbedStd) + '" title="' + esc(art.title) + '" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>' +
        '<div class="v7-media-bar">' +
          '<span>若当前视频禁止内嵌或代理受限，可切换线路或新窗打开原片</span>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm" id="btnYtSwitchHost" data-yt-mode="std">切换无痕线路</button>' +
            (ytWatchUrl ? '<a class="btn btn-sm" href="' + esc(ytWatchUrl) + '" target="_blank" rel="noopener noreferrer">在 YouTube 原网页播放 ↗</a>' : '') +
          '</div>' +
        '</div>'
      : '';

    bodyEl.innerHTML =
      '<div class="v7-article-wrap">' +
        '<h1 class="v7-article-title">' + esc(item.title || '正文读取受限') + '</h1>' +
        '<div class="qt-warn" style="margin:12px 0">' +
          '<b>连接提示：</b>' + esc(errMsg || '网络波动或本地服务已重启') +
          '<div class="hint" style="margin-top:6px">若您正开启 VPN 代理：系统已内置本机 VPN 端口（7890/7897/10809）与直连自动切换；若浏览器标签是旧服务端口，请刷新当前工作台页面。</div>' +
        '</div>' +
        (item.summary ? '<div class="v7-article-body v7-rf-' + esc(state.fontSize) + '"><p>' + esc(item.summary) + '</p></div>' : '') +
        '<div class="head-actions" style="margin-top:16px">' +
          '<button type="button" class="btn btn-primary btn-sm" id="btnRdRetry">重新读取正文</button>' +
          (item.url ? '<button type="button" class="btn btn-sm" id="btnRdRetryCopy">复制原文链接</button>' : '') +
        '</div>' +
      '</div>';
    bodyEl.onclick = async (e) => {
      if (e.target.id === 'btnRdRetry') return openNewsReader(id, true);
      if (e.target.id === 'btnRdRetryCopy' && item.url) {
        try { await navigator.clipboard.writeText(item.url); toast('已复制原文链接'); } catch (err) { toast(item.url); }
      }
    };
  }

  function applyFullscreenClass() {
    const dr = $('drawer');
    if (!dr) return;
    if (state.fullscreen) dr.classList.add('v7-reader-full');
    else dr.classList.remove('v7-reader-full');
  }

  function renderArticleContent(art) {
    const bodyEl = $('drawerBody');
    if (!bodyEl) return;
    applyFullscreenClass();
    $('drawerTitle').textContent = (art.category_label || '资讯') + ' · ' + (art.source || '站内精读');

    const statusTag = art.full_fetched === 1
      ? '<span class="tag success">站内完整正文</span>'
      : '<span class="tag neutral">核心摘要模式</span>';
    const ai = state.aiCache[art.id] || {};
    const hasAi = (ai.bullets && ai.bullets.length > 0) || !!ai.translated_html;

    let bodyHtml = art.content_html || '';
    if (hasAi && ai.translated_html && state.viewLang === 'zh') {
      bodyHtml = ai.translated_html;
    } else if (hasAi && ai.translated_html && state.viewLang === 'bi') {
      bodyHtml =
        '<div class="v7-bi-grid">' +
          '<div class="v7-bi-col"><div class="v7-bi-head">中文译文</div>' + ai.translated_html + '</div>' +
          '<div class="v7-bi-col"><div class="v7-bi-head">原文对照</div>' + (art.content_html || '') + '</div>' +
        '</div>';
    }

    const aiBoxHtml = ai.loading ? (
      '<div class="v7-ai-brief"><div class="v7-ai-head"><b>正在提炼 3 条核心摘要并生成中文译文…</b></div>' +
      '<div class="v7-skel-line" style="width:90%"></div><div class="v7-skel-line" style="width:76%"></div></div>'
    ) : hasAi ? (
      '<div class="v7-ai-brief">' +
        '<div class="v7-ai-head">' +
          '<b>AI 核心提炼 · 3 条要点</b>' +
          '<div class="head-actions">' +
            (ai.translated_html ? [['zh', '中文译文'], ['bi', '双语对照'], ['orig', '查看原文']].map(([lv, lb]) =>
              '<button type="button" class="btn btn-sm' + (state.viewLang === lv ? ' btn-primary' : '') + '" data-rd-lang="' + lv + '">' + lb + '</button>'
            ).join('') : '') +
            '<button type="button" class="btn btn-sm" id="btnRdAiRefresh">重新提炼</button>' +
          '</div>' +
        '</div>' +
        (ai.bullets && ai.bullets.length ? (
          '<ol class="v7-ai-bullets">' + ai.bullets.map((b) => '<li>' + esc(b) + '</li>').join('') + '</ol>'
        ) : '<div class="hint">已生成中文对照内容</div>') +
      '</div>'
    ) : (ai.err ? '<div class="qt-warn">' + esc(ai.err) + '</div>' : '');

    const ytMatch = (art.media_type === 'video' && art.media_url)
      ? art.media_url.match(/^https:\/\/www\.(?:youtube-nocookie|youtube)\.com\/embed\/([A-Za-z0-9_-]{6,20})/)
      : null;
    const ytVid = ytMatch ? ytMatch[1] : '';
    const ytEmbedStd = ytVid ? ('https://www.youtube.com/embed/' + ytVid + '?rel=0&modestbranding=1') : '';
    const ytEmbedNocookie = ytVid ? ('https://www.youtube-nocookie.com/embed/' + ytVid + '?rel=0&modestbranding=1') : '';
    const ytWatchUrl = (art.url && /^https?:\/\//i.test(art.url)) ? art.url : (ytVid ? ('https://www.youtube.com/watch?v=' + ytVid) : '');
    const ytHtml = ytVid
      ? '<div class="v7-media-embed"><iframe id="rdYtFrame" src="' + esc(ytEmbedStd) + '" title="' + esc(art.title) + '" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>' +
        '<div class="v7-media-bar">' +
          '<span>若当前视频禁止内嵌或代理受限，可切换线路或新窗打开原片</span>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm" id="btnYtSwitchHost" data-yt-mode="std">切换无痕线路</button>' +
            (ytWatchUrl ? '<a class="btn btn-sm" href="' + esc(ytWatchUrl) + '" target="_blank" rel="noopener noreferrer">在 YouTube 原网页播放 ↗</a>' : '') +
          '</div>' +
        '</div>'
      : '';

    bodyEl.innerHTML =
      '<div class="v7-read-progress-wrap">' +
        '<div class="v7-read-progress-track"><div class="v7-read-progress" id="rdProgress"></div></div>' +
        '<div class="v7-reader-bar">' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm" id="btnRdPrev"' + (art.prev_id ? '' : ' disabled') + ' data-rd-nav="' + (art.prev_id || 0) + '">‹ 上一篇</button>' +
            '<button type="button" class="btn btn-sm" id="btnRdNext"' + (art.next_id ? '' : ' disabled') + ' data-rd-nav="' + (art.next_id || 0) + '">下一篇 ›</button>' +
            [['sm', '小'], ['md', '中'], ['lg', '大']].map(([sz, lb]) =>
              '<button type="button" class="btn btn-sm' + (state.fontSize === sz ? ' btn-primary' : '') + '" data-rd-size="' + sz + '">字' + lb + '</button>'
            ).join('') +
          '</div>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm' + (hasAi ? '' : ' btn-primary') + '" id="btnRdAi"' + (ai.loading ? ' disabled' : '') + '>' + (ai.loading ? '提炼翻译中…' : '翻译成中文 / 3条摘要') + '</button>' +
            '<button type="button" class="btn btn-sm' + (state.fullscreen ? ' btn-primary' : '') + '" id="btnRdFull" title="快捷键 F 切换全屏">' + (state.fullscreen ? '退出全屏' : '专注全屏') + '</button>' +
            '<button type="button" class="btn btn-sm" id="btnRdBm">' + (art.bookmarked ? '已收藏' : '收藏') + '</button>' +
            '<button type="button" class="btn btn-sm" id="btnRdNote">转便签</button>' +
            '<button type="button" class="btn btn-sm" id="btnRdTodo">转待办</button>' +
            (art.url && /^https?:\/\//i.test(art.url) ? '<a class="btn btn-sm" href="' + esc(art.url) + '" target="_blank" rel="noopener noreferrer">' + (art.platform === 'youtube' ? 'YouTube 原片 ↗' : art.media_type === 'podcast' ? '节目主页 ↗' : art.platform === 'x' ? 'X 热点原链 ↗' : '打开原文 ↗') + '</a>' : '') +
            (art.url && art.media_type !== 'video' && art.media_type !== 'podcast' ? '<button type="button" class="btn btn-sm" id="btnRdRefetch">重抓正文</button>' : '') +
          '</div>' +
        '</div>' +
      '</div>' +
      '<article class="v7-article-wrap">' +
        '<h1 class="v7-article-title">' + esc(art.title) + '</h1>' +
        '<div class="v7-article-meta">' +
          statusTag +
          platformTag(art) +
          '<span>' + esc(art.source) + '</span>' +
          (art.author ? '<span>作者：' + esc(art.author) + '</span>' : '') +
          '<span>' + esc((art.published_at || '').slice(0, 16)) + '</span>' +
          (art.duration ? '<span>' + esc(art.duration) + '</span>' : '<span>约 ' + (art.read_minutes || 1) + ' 分钟读完</span>') +
        '</div>' +
        ytHtml +
        (art.media_type === 'podcast' && art.media_url && /^https?:\/\//i.test(art.media_url)
          ? '<div class="v7-pod-player">' +
              (art.cover_image ? '<img class="v7-pod-art" src="' + esc(art.cover_image) + '" alt="" referrerpolicy="no-referrer">' : '') +
              '<div class="v7-pod-meta">' +
                '<b>' + esc(art.source || '海外音频播客') + '</b>' +
                '<span>' + esc(art.duration || 'Audio Podcast') + '</span>' +
                '<audio controls preload="none" src="' + esc(art.media_url) + '"></audio>' +
              '</div>' +
            '</div>'
          : '') +
        aiBoxHtml +
        (art.cover_image && art.media_type !== 'video' && art.media_type !== 'podcast' && !(art.content_html || '').includes(art.cover_image)
          ? '<img class="v7-article-cover" src="' + esc(art.cover_image) + '" alt="" referrerpolicy="no-referrer" onerror="this.style.display=\'none\'">'
          : '') +
        (art.action_tip ? '<div class="v7-nr-tip"><b>工作台提示：</b>' + esc(art.action_tip) + '</div>' : '') +
        (art.full_fetched === -1 && art.url ? (
          '<div class="qt-warn" style="display:flex;justify-content:space-between;align-items:center;gap:10px">' +
            '<span>该媒体源站设有动态脚本或登录墙，已为您提供清晰摘要；如需追溯可复制链接。</span>' +
            '<button type="button" class="btn btn-sm" id="btnRdCopyUrl">复制链接</button>' +
          '</div>'
        ) : '') +
        '<div class="v7-article-body v7-rf-' + esc(state.fontSize) + '" id="rdBodyText">' + bodyHtml + '</div>' +
      '</article>';

    bodyEl.scrollTop = 0;
    bodyEl.onscroll = () => {
      const p = $('rdProgress');
      if (!p) return;
      const max = Math.max(1, bodyEl.scrollHeight - bodyEl.clientHeight);
      const ratio = Math.min(1, Math.max(0, bodyEl.scrollTop / max));
      p.style.transform = 'scaleX(' + ratio.toFixed(3) + ')';
    };

    const runAiAssist = async (force) => {
      state.aiCache[art.id] = { ...(state.aiCache[art.id] || {}), loading: true, err: '' };
      renderArticleContent(art);
      try {
        const res = await api('/api/news/ai-assist', { id: art.id, force: !!force });
        if (state.readerOpenId !== art.id) return;
        if (res && res.ok) {
          state.aiCache[art.id] = {
            bullets: res.bullets || [],
            translated_html: res.translated_html || '',
            is_zh: !!res.is_zh,
            loading: false,
            err: '',
          };
          state.viewLang = (res.translated_html && !res.is_zh) ? 'zh' : 'orig';
          toast(res.message || '已完成提炼与翻译');
        } else {
          state.aiCache[art.id] = { loading: false, err: (res && res.message) || '摘要生成失败' };
        }
      } catch (err) {
        if (state.readerOpenId !== art.id) return;
        state.aiCache[art.id] = { loading: false, err: '请求超时或网络异常：' + (err.message || err) };
      }
      renderArticleContent(art);
    };

    bodyEl.onclick = async (e) => {
      const nav = e.target.closest('[data-rd-nav]');
      if (nav && +nav.dataset.rdNav) {
        return openNewsReader(+nav.dataset.rdNav);
      }
      const sz = e.target.closest('[data-rd-size]');
      if (sz) {
        state.fontSize = sz.dataset.rdSize;
        try { localStorage.setItem('td_reader_size', state.fontSize); } catch (err) {}
        renderArticleContent(art);
        return;
      }
      const lg = e.target.closest('[data-rd-lang]');
      if (lg) {
        state.viewLang = lg.dataset.rdLang;
        renderArticleContent(art);
        return;
      }
      if (e.target.id === 'btnRdFull') {
        state.fullscreen = !state.fullscreen;
        renderArticleContent(art);
        return;
      }
      if (e.target.id === 'btnRdAi') {
        return runAiAssist(false);
      }
      if (e.target.id === 'btnRdAiRefresh') {
        return runAiAssist(true);
      }
      if (e.target.id === 'btnRdBm') {
        const nextVal = !art.bookmarked;
        const r = await api('/api/news/bookmark', { id: art.id, bookmarked: nextVal });
        toast(r.message, !r.ok);
        if (r.ok) { art.bookmarked = nextVal ? 1 : 0; renderArticleContent(art); loadNews(true); }
        return;
      }
      if (e.target.id === 'btnRdNote') {
        const aiSummary = (state.aiCache[art.id] && state.aiCache[art.id].bullets || []).join('\n• ');
        const txt = aiSummary ? ('核心要点：\n• ' + aiSummary) : (art.summary || '').slice(0, 260);
        const r = await api('/api/ws/note/save', { content: '【' + art.category_label + ' · ' + art.source + '】' + art.title + '\n' + txt, color: 'blue' });
        toast(r.ok ? '已保存文章要点到「便签」' : r.message, !r.ok);
        return;
      }
      if (e.target.id === 'btnRdTodo') {
        const r = await api('/api/todo/add', { title: '跟进资讯：' + art.title.slice(0, 48), summary: art.action_tip || art.summary, kind: 'task', priority: 'normal' });
        toast(r.ok ? '已生成待办提醒' : r.message, !r.ok);
        if (typeof refreshTodoBadge === 'function') refreshTodoBadge();
        return;
      }
      if (e.target.id === 'btnYtSwitchHost') {
        const frame = $('rdYtFrame');
        if (frame && ytVid) {
          const isStd = e.target.dataset.ytMode !== 'nocookie';
          frame.src = isStd ? ytEmbedNocookie : ytEmbedStd;
          e.target.dataset.ytMode = isStd ? 'nocookie' : 'std';
          e.target.textContent = isStd ? '切回标准线路' : '切换无痕线路';
          toast(isStd ? '已切换为 youtube-nocookie 无痕嵌入线路' : '已切换为 youtube.com 标准嵌入线路');
        }
        return;
      }
      if (e.target.id === 'btnRdRefetch') {
        return openNewsReader(art.id, true);
      }
      if (e.target.id === 'btnRdCopyUrl' && art.url) {
        try {
          await navigator.clipboard.writeText(art.url);
          toast('已复制原文链接到剪贴板');
        } catch (err) {
          toast('链接：' + art.url);
        }
      }
    };
  }

  async function loadNews(silent) {
    const qs = new URLSearchParams({
      category: (state.cat !== 'all' && state.cat !== 'bookmarked') ? state.cat : '',
      region: state.region,
      bookmarked: state.cat === 'bookmarked' ? '1' : '',
      q: state.q,
      limit: '36',
    });
    try {
      const d = await api('/api/news/feed?' + qs.toString());
      if (!d || !d.ok) return;
      state.items = d.items || [];
      state.ticker = d.ticker || [];
      state.counts = d.counts || {};
      state.meta = d.meta || {};
      renderTicker();
      renderNewsHub();
    } catch (e) {
      if (!silent) showError(e);
    }
  }

  async function openSourcesDrawer() {
    let d;
    try { d = await api('/api/news/sources'); } catch (e) { return showError(e); }
    const drawer = $('drawer');
    if (drawer) drawer.classList.remove('v7-reader-wide', 'v7-drawer-wide');
    const sc = d.schedule || { enabled: true, daily_time: '08:00', auto_fetch_on_start: true };
    const catOpts = Object.keys(d.categories || {}).map((k) => '<option value="' + k + '">' + esc(d.categories[k]) + '</option>').join('');
    $('drawerTitle').textContent = '国内外全媒体、YouTube、播客与 X 热点订阅 (' + (d.items || []).length + ')';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML =
      '<form id="newsSchedForm" class="v7-sched-box">' +
        '<div class="v7-nc-top"><b>每日定时自动抓取计划</b><span class="hint">' +
          (sc.last_daily_at ? '最近定时完成：' + esc(sc.last_daily_at) : '将在每天设定时间及开机后自动抓取播客/视频/资讯') +
        '</span></div>' +
        '<div class="form-row">' +
          '<label class="v7-check-row"><input type="checkbox" name="enabled" id="schedEnabled"' + (sc.enabled !== false ? ' checked' : '') + '><span>开启每日自动抓取</span></label>' +
          '<label class="field" style="max-width:160px"><span>每日执行时间</span><input type="time" class="input" name="daily_time" value="' + esc(sc.daily_time || '08:00') + '" style="height:34px"></label>' +
          '<label class="v7-check-row"><input type="checkbox" name="auto_fetch_on_start" id="schedStartup"' + (sc.auto_fetch_on_start !== false ? ' checked' : '') + '><span>启动工作台补抓当日</span></label>' +
        '</div>' +
        '<div class="form-actions"><button type="submit" class="btn btn-sm btn-primary">保存每日定时计划</button></div>' +
      '</form>' +
      '<div class="hint" style="margin-bottom:12px">已预置覆盖时政、外贸、财经、科技、销售、管理、国外播客、YouTube 热点视频与 X 热点的 36 路订阅源，直接粘贴 YouTube 频道页链接（/channel/UC...）也可自动识别。</div>' +
      '<form id="newsSrcForm" class="form" style="margin-bottom:16px">' +
        '<div class="form-row"><label class="field"><span>订阅名称</span><input class="input" name="name" placeholder="例如：All-In / X 行业热点" required></label>' +
        '<label class="field"><span>所属频道</span><select class="select" name="category">' + catOpts + '</select></label></div>' +
        '<div class="form-row"><label class="field"><span>媒体区域</span><select class="select" name="region"><option value="global">国际媒体 / 海外视频</option><option value="cn">国内中文</option></select></label>' +
        '<label class="field"><span>RSS / Atom / YouTube 频道地址</span><input class="input" name="url" placeholder="https://www.youtube.com/channel/UC... 或 RSS URL" required></label></div>' +
        '<div class="form-actions"><button type="submit" class="btn btn-primary btn-sm">添加订阅源</button>' +
        '<button type="button" class="btn btn-sm" id="btnSrcReset">恢复默认全部订阅源</button></div>' +
      '</form>' +
      '<div class="v7-src-list">' +
      (d.items || []).map((s) =>
        '<div class="v7-src-row"><div><b>' + esc(s.name) + '</b> <span class="tag blue">' + esc(CAT_LABELS[s.category] || s.category) + '</span> ' +
        '<span class="tag neutral">' + (s.region === 'global' ? '国际' : '国内') + '</span>' +
        '<div class="hint">' + esc(cut(s.url, 65)) + '</div>' +
        '<div class="hint">' + (s.last_ok_at ? '上次成功：' + esc(s.last_ok_at) : s.last_error ? '最近提示：' + esc(cut(s.last_error, 45)) : '等待首次抓取') + '</div></div>' +
        '<div class="head-actions">' +
          '<button type="button" class="btn btn-sm" data-src-tog="' + s.id + '" data-en="' + (s.enabled ? 0 : 1) + '">' + (s.enabled ? '停用' : '启用') + '</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-src-del="' + s.id + '">删</button>' +
        '</div></div>'
      ).join('') + '</div>';
    drawer.classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');

    $('newsSchedForm').onsubmit = async (e) => {
      e.preventDefault();
      const body = {
        enabled: !!($('schedEnabled') && $('schedEnabled').checked),
        daily_time: ($('newsSchedForm').querySelector('[name="daily_time"]') || {}).value || '08:00',
        auto_fetch_on_start: !!($('schedStartup') && $('schedStartup').checked),
      };
      try {
        const r = await api('/api/news/schedule', body);
        toast(r.message, !r.ok);
        if (r.ok) { loadNews(true); openSourcesDrawer(); }
      } catch (err) { showError(err); }
    };
    $('newsSrcForm').onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      try {
        const r = await api('/api/news/source/save', body);
        toast(r.message, !r.ok);
        if (r.ok) openSourcesDrawer();
      } catch (err) { showError(err); }
    };
    $('drawerBody').onclick = async (e) => {
      if (e.target.id === 'btnSrcReset') {
        const r = await api('/api/news/sources/reset', {});
        toast(r.message, !r.ok);
        if (r.ok) openSourcesDrawer();
        return;
      }
      const tog = e.target.closest('[data-src-tog]');
      if (tog) {
        const r = await api('/api/news/source/toggle', { id: +tog.dataset.srcTog, enabled: tog.dataset.en === '1' });
        toast(r.message, !r.ok);
        if (r.ok) openSourcesDrawer();
        return;
      }
      const del = e.target.closest('[data-src-del]');
      if (del) {
        const r = await api('/api/news/source/delete', { id: +del.dataset.srcDel });
        toast(r.message, !r.ok);
        if (r.ok) openSourcesDrawer();
      }
    };
  }

  function wireNewsHub() {
    const hub = $('tdNewsHub');
    if (!hub || hub.dataset.wired) return;
    hub.dataset.wired = '1';
    window.addEventListener('resize', positionPillGlider);
    hub.addEventListener('click', async (e) => {
      if (e.target.id === 'btnNewsRefresh') {
        const b = e.target;
        b.disabled = true; b.textContent = '并发抓取中…';
        try {
          const r = await api('/api/news/refresh', {});
          toast(r.message, !r.ok);
          await loadNews(true);
        } catch (err) { showError(err); }
        finally { b.disabled = false; b.textContent = '立即刷新实时源'; }
        return;
      }
      if (e.target.id === 'btnNewsMoreToggle') {
        state.listExpanded = !state.listExpanded;
        const mask = $('newsMoreMask');
        if (mask) mask.classList.toggle('open', state.listExpanded);
        const rest = e.target.dataset.rest || '';
        e.target.textContent = state.listExpanded ? ('收起其余 ' + rest + ' 条报道 ▴') : ('展开其余 ' + rest + ' 条实时报道 ▾');
        return;
      }
      if (e.target.id === 'btnNewsSources' || e.target.id === 'btnNewsSchedQuick') return openSourcesDrawer();
      if (e.target.id === 'btnNewsSearch') {
        state.q = ($('newsSearchInput') || {}).value || '';
        return loadNews();
      }
      const bm = e.target.closest('[data-news-bm]');
      if (bm) {
        e.stopPropagation();
        const r = await api('/api/news/bookmark', { id: +bm.dataset.newsBm, bookmarked: bm.dataset.val === '1' });
        toast(r.message, !r.ok);
        return loadNews(true);
      }
      const cat = e.target.closest('[data-news-cat]');
      if (cat) {
        state.cat = cat.dataset.newsCat;
        return loadNews();
      }
      const reg = e.target.closest('[data-news-reg]');
      if (reg) {
        state.region = reg.dataset.newsReg;
        return loadNews();
      }
      const op = e.target.closest('[data-news-open]');
      if (op) {
        return openNewsReader(+op.dataset.newsOpen);
      }
    });
    hub.addEventListener('keydown', (e) => {
      if (e.target.id === 'newsSearchInput' && e.key === 'Enter') {
        state.q = e.target.value || '';
        loadNews();
      }
    });
  }

  // 清理阅读器专属宽抽屉与全屏类，避免影响系统其他抽屉
  if (typeof window.closeDrawer === 'function' && !window._v7ReaderCloseHooked) {
    window._v7ReaderCloseHooked = true;
    const _origClose = window.closeDrawer;
    window.closeDrawer = function () {
      state.readerOpenId = 0;
      state.fullscreen = false;
      const dr = $('drawer');
      if (dr) dr.classList.remove('v7-reader-wide', 'v7-reader-full', 'v7-drawer-wide');
      return _origClose.apply(this, arguments);
    };
  }

  // 键盘翻篇与 F 全屏快捷键（阅读器开启时生效）
  document.addEventListener('keydown', (e) => {
    const dr = $('drawer');
    if (!dr || !dr.classList.contains('show') || !dr.classList.contains('v7-reader-wide')) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (e.key === 'f' || e.key === 'F') {
      const bf = $('btnRdFull');
      if (bf) bf.click();
    } else if (e.key === 'ArrowLeft') {
      const p = $('btnRdPrev');
      if (p && !p.disabled && +p.dataset.rdNav) openNewsReader(+p.dataset.rdNav);
    } else if (e.key === 'ArrowRight') {
      const n = $('btnRdNext');
      if (n && !n.disabled && +n.dataset.rdNav) openNewsReader(+n.dataset.rdNav);
    }
  });

  const _origLoadToday = window.loadToday;
  window.loadToday = async function (silent) {
    renderWorkflowBar();
    wireNewsHub();
    loadNews(true);
    if (typeof _origLoadToday === 'function') {
      return _origLoadToday(silent);
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { renderWorkflowBar(); wireNewsHub(); loadNews(true); });
  } else {
    renderWorkflowBar(); wireNewsHub(); loadNews(true);
  }
})();
