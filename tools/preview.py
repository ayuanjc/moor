#!/usr/bin/env python3
"""Moor 界面预览。

只做一件事：把 ui/ 当静态站服务，并让 /api/state 故意回 503 —
前端因此走内置样例数据，不需要后端也能看完整的三个视图。

    python tools/preview.py          # http://127.0.0.1:5173/
    python tools/preview.py 8080
"""
from __future__ import annotations

import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "ui")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=UI, **kw)

    def log_message(self, *a):  # 预览时不需要请求日志
        pass

    def do_GET(self):
        if self.path.split("?")[0] == "/api/state":
            body = b'{"ok":false,"error":"preview: no backend"}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("", "/"):
            self.path = "/index.html"
        super().do_GET()


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
    print(f"Moor 预览：http://127.0.0.1:{port}/  （样例数据，后端未接）")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
