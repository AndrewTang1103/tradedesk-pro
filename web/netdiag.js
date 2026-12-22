/* v6.0.1 网络诊断：同步失败、AI 连不上时，看是哪一步不通 */
(function () {
  const $id = (x) => document.getElementById(x);
  async function openDiag() {
    openDrawer('网络诊断', '<div class="empty">正在逐个检查：域名解析 → 建立连接 → 加密握手…大约 10–30 秒</div>');
    let d; try { d = await api('/api/net/diagnose'); } catch (e) { $('drawerBody').innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    const ok = (b) => '<span class="tag ' + (b ? 'success' : 'danger') + '">' + (b ? '通' : '不通') + '</span>';
    $('drawerBody').innerHTML =
      '<div class="nd-adv">' + d.advice.map((a) => '<p>' + esc(a) + '</p>').join('') + '</div>' +
      '<div class="sec-title">逐个地址</div><table class="table"><tbody>' + d.rows.map((r) =>
        '<tr><td><b>' + esc(r.label) + '</b><div class="hint">' + esc(r.host + ':' + r.port) + '</div></td><td>' + ok(r.ok) + '</td><td class="hint">' +
        (r.ok ? '解析 ' + r.dns_ms + ' ms · 连接 ' + r.tcp_ms + ' ms · ' + esc(r.tls || '') : '卡在「' + esc(r.step) + '」：' + esc(r.error)) + '</td></tr>').join('') + '</tbody></table>' +
      (d.http.length ? '<div class="sec-title">AI 接口：各种连接方式</div><table class="table"><tbody>' + d.http.map((h) =>
        '<tr><td>' + esc(h.mode) + '</td><td>' + ok(h.ok) + '</td><td class="hint">' + esc(h.ok ? (h.ms + ' ms' + (h.note ? ' · ' + h.note : '')) : h.error) + '</td></tr>').join('') + '</tbody></table>' : '') +
      '<div class="sec-title">代理</div><p class="hint">系统代理：' + esc(d.system_proxy || '没设') +
        (d.system_proxy ? (d.proxy_alive ? '（在运行）' : '（<b>没在运行</b>）') : '') + ' · 手动代理：' + esc(d.manual_proxy || '没填') + ' · 程序现在用：' + esc(d.mode) + '</p>' +
      '<div class="form-actions"><button class="btn btn-primary" id="ndAgain">再测一次</button></div>';
    $id('ndAgain').onclick = openDiag;
  }
  window.tdNetDiag = openDiag;
  const b = $id('btnNetDiag'); if (b) b.onclick = openDiag;
  const sv = $id('btnNetSave');
  if (sv) sv.onclick = async () => { const r = await api('/api/net/settings', { proxy: $id('sNetProxy').value, reset: 1 }); toast(r.message, !r.ok); };
  api('/api/net/settings').then((r) => { if (r && $id('sNetProxy')) $id('sNetProxy').value = r.proxy || ''; }).catch(() => {});
})();
