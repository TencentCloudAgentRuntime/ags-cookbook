// Service Worker for access_token injection
// Scope: /  (outer SW，覆盖所有服务：VSCode、NoVNC、ttyd 等)
// - 所有同源 GET/HEAD 请求添加 X-Access-Token 请求头（不改 URL）
// - 拦截 HTML navigate 响应，注入 WebSocket patch 脚本（WS 无法加 header，仍用 URL param）
// - 处理 SET_TOKEN 消息，将 token 存入 IndexedDB（inner SW 共享读取）
// - 拦截 navigate 请求时，自动从 URL 提取 access_token 并存入 DB（支持直链进入 NoVNC/ttyd）

var DB_NAME = 'vscode-sw';
var DB_VERSION = 1;
var STORE_NAME = 'config';
var TOKEN_KEY = 'access_token';

// 内存缓存：SW 生命周期内无需每次读 IndexedDB，也消除写 DB 异步导致的竞态
var _cachedToken = null;

// ── IndexedDB helpers ──────────────────────────────────────────────────────

function openDB() {
  return new Promise(function (resolve, reject) {
    var req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = function (e) {
      e.target.result.createObjectStore(STORE_NAME);
    };
    req.onsuccess = function (e) { resolve(e.target.result); };
    req.onerror = function (e) { reject(e.target.error); };
  });
}

function getToken() {
  if (_cachedToken) return Promise.resolve(_cachedToken);
  return openDB().then(function (db) {
    return new Promise(function (resolve, reject) {
      var tx = db.transaction(STORE_NAME, 'readonly');
      tx.oncomplete = tx.onabort = function () { db.close(); };
      var req = tx.objectStore(STORE_NAME).get(TOKEN_KEY);
      req.onsuccess = function (e) {
        _cachedToken = e.target.result || null;
        resolve(_cachedToken);
      };
      req.onerror = function (e) { reject(e.target.error); };
    });
  });
}

function setToken(token) {
  _cachedToken = token;
  return openDB().then(function (db) {
    return new Promise(function (resolve, reject) {
      var tx = db.transaction(STORE_NAME, 'readwrite');
      tx.oncomplete = function () { db.close(); resolve(); };
      tx.onabort = function () { db.close(); reject(tx.error); };
      tx.objectStore(STORE_NAME).put(token, TOKEN_KEY);
    });
  });
}

// ── WebSocket patch 脚本生成器────────────────────────────────────────────
// WS 连接无法加 header，仍需 URL param。token 内联为字面量，同步执行。

function makeWsPatchScript(token) {
  var escaped = JSON.stringify(token).replace(/</g, '\\u003c');
  return '<script>(function(){'
    + 'var t=' + escaped + ';'
    + 'var OW=window.WebSocket;'
    + 'window.WebSocket=function(u,p){'
    + 'if(typeof u==="string"){var dest=new URL(u,document.baseURI);'
    + 'if(dest.origin.replace(/^ws/,"http")===location.origin&&!dest.searchParams.has("access_token"))'
    + '{dest.searchParams.set("access_token",t);u=dest.href;}}'
    + 'return p!==undefined?new OW(u,p):new OW(u);};'
    + 'Object.setPrototypeOf(window.WebSocket,OW);'
    + '})();<\/script>';
}

// ── SW lifecycle ──────────────────────────────────────────────────────────

self.addEventListener('install', function (e) {
  e.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', function (e) {
  e.waitUntil(self.clients.claim());
});

// ── Message: SET_TOKEN ────────────────────────────────────────────────────

self.addEventListener('message', function (e) {
  if (e.data && e.data.type === 'SET_TOKEN') {
    var port = e.ports[0];
    e.waitUntil(setToken(e.data.token)
      .then(function () { if (port) port.postMessage('ok'); })
      .catch(function (err) { if (port) port.postMessage(String(err)); }));
  }
});

// ── Fetch: 所有同源请求加 X-Access-Token header ───────────────────────────

self.addEventListener('fetch', function (e) {
  var req = e.request;

  if (req.method !== 'GET' && req.method !== 'HEAD') return;
  // 不拦截 SW 脚本自身，避免循环
  if (req.url.indexOf('vscode-sw.js') !== -1) return;
  if (req.url.indexOf('vscode-sw-boot.html') !== -1) return;
  // 仅拦截同源请求
  if (new URL(req.url).origin !== self.location.origin) return;

  var isNavigate = req.mode === 'navigate';

  // navigate 时：优先从 URL 提取 token 并更新到 DB
  // 这样直接打开 /novnc/?access_token=... 或 /ttyd/?access_token=... 也能生效
  var urlToken = null;
  if (isNavigate) {
    try {
      urlToken = new URL(req.url).searchParams.get('access_token');
    } catch (e) {}
  }

  e.respondWith(
    (urlToken ? setToken(urlToken) : Promise.resolve())
      .then(function () { return getToken(); })
      .then(function (token) {
        if (!token) return fetch(req);

        var headers = new Headers(req.headers);
        // 用 header 传递 token，不修改 URL
        headers.set('X-Access-Token', token);
        if (isNavigate) {
          // 禁用压缩，以便能读取并修改 HTML 响应体
          headers.set('Accept-Encoding', 'identity');
        }

        var fetchReq = new Request(req.url, {
          method: req.method,
          headers: headers,
          mode: (isNavigate || req.mode === 'no-cors') ? 'same-origin' : req.mode,
          credentials: req.credentials,
          cache: req.cache,
          redirect: req.redirect,
        });

        return fetch(fetchReq).then(function (resp) {
          // 仅对 HTML 导航响应注入 WS patch
          if (!isNavigate) return resp;
          var ct = resp.headers.get('content-type') || '';
          if (ct.indexOf('text/html') < 0) return resp;

          return resp.text().then(function (html) {
            var patch = makeWsPatchScript(token);
            var injected = html.indexOf('</head>') >= 0
              ? html.replace('</head>', () => patch + '</head>')
              : patch + html;

            var newHeaders = new Headers(resp.headers);
            newHeaders.delete('content-length');
            newHeaders.delete('content-encoding');
            // 移除 CSP，允许 inline script 执行
            newHeaders.delete('content-security-policy');
            newHeaders.delete('x-content-security-policy');
            newHeaders.delete('x-webkit-csp');

            return new Response(injected, {
              status: resp.status,
              statusText: resp.statusText,
              headers: newHeaders,
            });
          });
        });
      }).catch(function () {
        return fetch(req);
      })
  );
});
