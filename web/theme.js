/* 在页面画出来之前就定好浅色/深色，避免先白后黑闪一下。 */
(function () {
  var t = '';
  try { t = localStorage.getItem('td_theme') || ''; } catch (e) {}
  if (t === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
  // 界面动效（v5.8）：默认打开，不跟着 Windows「显示动画」走；可在 系统设置 → 外观 改成「关」或「跟随系统」
  var m = 'on';
  try { m = localStorage.getItem('td_motion') || 'on'; } catch (e) {}
  var reduce = m === 'off' || (m === 'system' && window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  if (reduce) document.documentElement.setAttribute('data-motion', 'reduce');
})();

/* v6.0.2 页面脚本出错时：记进「运行日志」，并在页面底部提示一次，方便截图排查 */
(function () {
  var sent = 0;
  function report(msg, src, line, col, stack) {
    if (sent >= 5) return;
    sent++;
    var text = String(msg || '') + (src ? ' @ ' + String(src).split('/').pop() + ':' + (line || 0) + ':' + (col || 0) : '');
    try {
      fetch('/api/clientlog', { method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive: true,
        body: JSON.stringify({ message: text, stack: String(stack || '').slice(0, 1500), page: location.pathname }) });
    } catch (e) { /* 记不了就算了 */ }
    if (sent > 1) return;
    var show = function () {
      if (!document.body || document.getElementById('tdErrBar')) return;
      var b = document.createElement('div');
      b.id = 'tdErrBar';
      b.setAttribute('role', 'status');
      b.style.cssText = 'position:fixed;left:16px;bottom:16px;max-width:560px;z-index:3000;background:#fdecea;color:#8a1c12;border-radius:12px;padding:10px 36px 10px 14px;font-size:13px;line-height:1.5;box-shadow:0 6px 20px rgba(0,0,0,.15)';
      b.textContent = '页面有一段脚本出错了（已记进「运行日志」）：' + text + '。不影响的功能照常能用；截图发给开发者就能定位。';
      var x = document.createElement('button');
      x.textContent = '×'; x.setAttribute('aria-label', '关闭');
      x.style.cssText = 'position:absolute;right:8px;top:6px;border:0;background:transparent;font-size:18px;color:inherit;cursor:pointer';
      x.onclick = function () { b.remove(); };
      b.appendChild(x);
      document.body.appendChild(b);
    };
    if (document.body) show(); else document.addEventListener('DOMContentLoaded', show);
  }
  window.addEventListener('error', function (e) {
    if (e && e.message && /ResizeObserver loop/i.test(String(e.message))) return;
    if (e && e.message) report(e.message, e.filename, e.lineno, e.colno, e.error && e.error.stack);
  });
  window.addEventListener('unhandledrejection', function (e) {
    var r = e && e.reason;
    if (r && (r.name === 'AbortError' || /Failed to fetch|NetworkError/.test(String(r.message || r)))) return;   // 网络断开不算脚本错
    report('未处理的异步错误：' + (r && r.message || r), '', 0, 0, r && r.stack);
  });
})();
