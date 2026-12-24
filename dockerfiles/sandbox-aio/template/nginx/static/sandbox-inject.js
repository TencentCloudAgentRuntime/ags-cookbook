// sandbox-inject.js
// 由 nginx sub_filter 注入到所有 HTML 页面
// 职责：
//   1. 立即（同步）patch window.WebSocket，给同源 WS 连接追加 access_token URL 参数
//      -- 在页面任何 JS 执行之前生效，无需等待 SW，第一次访问即有效
//   2. 在后台注册 Service Worker，存储 token，用于为 HTTP 请求添加 X-Access-Token header
(function () {
  var token = new URLSearchParams(location.search).get('access_token') || '';
  if (!token) return;

  // ── 1. 同步 patch WebSocket ───────────────────────────────────────────────
  var OrigWS = window.WebSocket;
  window.WebSocket = function (url, protocols) {
    if (typeof url === 'string') {
      var target = new URL(url, document.baseURI);
      if (target.origin.replace(/^ws/, 'http') === location.origin && !target.searchParams.has('access_token')) {
        target.searchParams.set('access_token', token);
        url = target.href;
      }
    }
    return protocols !== undefined ? new OrigWS(url, protocols) : new OrigWS(url);
  };
  Object.setPrototypeOf(window.WebSocket, OrigWS);

  // ── 2. 后台注册 SW，存储 token ────────────────────────────────────────────
  if (!('serviceWorker' in navigator)) return;
  navigator.serviceWorker.register('/vscode-sw.js', { scope: '/' })
    .then(function (reg) {
      function store(sw) {
        var ch = new MessageChannel();
        sw.postMessage({ type: 'SET_TOKEN', token: token }, [ch.port2]);
      }
      if (reg.active) {
        store(reg.active);
      } else {
        var sw = reg.installing || reg.waiting;
        if (sw) sw.addEventListener('statechange', function () {
          if (sw.state === 'activated') store(sw);
        });
      }
    })
    .catch(function () {});
})();
