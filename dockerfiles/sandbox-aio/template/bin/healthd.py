#!/usr/bin/env python3
import http.server, socket, urllib.request, json

HTTP_CHECKS = [
    ("uvicorn", "http://localhost:49999/health"),
    ("vscode",  "http://localhost:8080/healthz"),
    ("ttyd",    "http://localhost:49984/"),
    ("novnc",   "http://localhost:6901/"),
    ("envd",    "http://localhost:49983/health"),
]
TCP_CHECKS = []

def is_ready():
    for name, url in HTTP_CHECKS:
        try:
            urllib.request.urlopen(url, timeout=2)
        except:
            return False, name
    for name, host, port in TCP_CHECKS:
        try:
            s = socket.create_connection((host, port), timeout=2)
            s.close()
        except:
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
