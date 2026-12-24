// vscode-inner-sw.js
// 替换 code-server 自带的 stub serviceWorker.js
// Scope: /vscode/  (由 nginx 在对应路径返回此脚本)
// 职责：
//   - 拦截 /vscode/ 范围内所有 GET/HEAD 请求，添加 X-Access-Token header
//   - 拦截 HTML navigate 响应，注入 WS patch script（WS 无法加 header，仍用 URL param）
//   - 从 IndexedDB（与 outer SW 共享同一 DB）读取 token

var DB_NAME = 'vscode-sw';
var DB_VERSION = 1;
var STORE_NAME = 'config';
var TOKEN_KEY = 'access_token';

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
  return openDB().then(function (db) {
    return new Promise(function (resolve, reject) {
      var tx = db.transaction(STORE_NAME, 'readonly');
      tx.oncomplete = tx.onabort = function () { db.close(); };
      var req = tx.objectStore(STORE_NAME).get(TOKEN_KEY);
      req.onsuccess = function (e) { resolve(e.target.result || null); };
      req.onerror = function (e) { reject(e.target.error); };
    });
  });
}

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

self.addEventListener('install', function (e) {
  e.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', function (e) {
  e.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET' && req.method !== 'HEAD') return;
  // 不拦截 SW 脚本自身
  if (req.url.indexOf('serviceWorker.js') !== -1) return;
  // 仅同源
  if (new URL(req.url).origin !== self.location.origin) return;

  e.respondWith(
    getToken().then(function (token) {
      if (!token) return fetch(req);

      var isNavigate = req.mode === 'navigate';
      var headers = new Headers(req.headers);
      headers.set('X-Access-Token', token);
      if (isNavigate) {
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
