"""Moor 启动入口：python run.py"""
from __future__ import annotations

import sys
import threading

from moor.app import App
from moor.webui import serve


def main() -> int:
    app = App()
    app.start()
    httpd, url = serve(app)
    print("按 Ctrl+C 退出", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…", flush=True)
    finally:
        httpd.server_close()
        app.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
