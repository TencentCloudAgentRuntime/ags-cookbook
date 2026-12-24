#!/usr/bin/env python3
import http.server
import json
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait

HTTP_CHECKS = [
    ("uvicorn", "http://127.0.0.1:49999/health"),
    ("vscode",  "http://127.0.0.1:8080/healthz"),
    ("ttyd",    "http://127.0.0.1:49984/"),
    ("novnc",   "http://127.0.0.1:6901/"),
    ("chromium", "http://127.0.0.1:9222/json/version"),
    ("envd",    "http://127.0.0.1:49983/health"),
]
TCP_CHECKS = [("x11vnc", "127.0.0.1", 5901)]
POOL = ThreadPoolExecutor(max_workers=len(HTTP_CHECKS) + len(TCP_CHECKS))


def check_http(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=1):
        pass


def check_tcp(host, port):
    with socket.create_connection((host, port), timeout=1):
        pass


def is_ready():
    checks = {name: POOL.submit(check_http, url) for name, url in HTTP_CHECKS}
    checks.update({name: POOL.submit(check_tcp, host, port) for name, host, port in TCP_CHECKS})
    _, pending = wait(checks.values(), timeout=1.5)
    for future in pending:
        future.cancel()
    for name, future in checks.items():
        if future in pending or future.exception() is not None:
            return False, name
    return True, None


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok, failed = is_ready()
        if ok:
            body = json.dumps({"status": "ok"}).encode()
            self.send_response(200)
        else:
            body = json.dumps({"status": "starting", "waiting_for": failed}).encode()
            self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

http.server.HTTPServer(("127.0.0.1", 49985), H).serve_forever()
