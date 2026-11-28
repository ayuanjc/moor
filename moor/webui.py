"""本地 Web 界面：一个 GET 拿状态，一组 POST 做动作。

只绑 127.0.0.1，只认 Host 是本机，所有响应带 CSP —— 这个端口上有出口 IP、
有订阅链接，不能让同机的其它网页顺手读走。
"""
from __future__ import annotations

import json
import logging
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import paths
from .app import VERSION

log = logging.getLogger("webui")

_CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'")
_STATIC = {"/": "index.html", "/index.html": "index.html", "/app.css": "app.css",
           "/app.js": "app.js", "/mark.svg": "mark.svg", "/favicon.ico": ""}
_HOSTS = {"127.0.0.1", "localhost"}


def _flag(value, key: str = "on") -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "on", "yes"):
            return True
        if low in ("0", "false", "off", "no", ""):
            return False
    raise ValueError(key + " 只能是 true/false/1/0/on/off")


def _make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Moor/" + VERSION
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 不把访问日志混进 app.log
            return

        # ── 工具 ──
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", _CSP)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(code, body, "application/json; charset=utf-8")

        def _ok(self, note: str = "") -> None:
            out = {"ok": True, "state": app.state_view()}
            if note:
                out["warning"] = str(note)
            self._json(out)

        def _fail(self, why: str, code: int = 200) -> None:
            self._json({"ok": False, "error": why, "state": app.state_view()}, code)

        def _host_ok(self) -> bool:
            host = str(self.headers.get("Host") or "").split(":")[0].strip().lower()
            return (not host) or host in _HOSTS

        # ── GET ──
        def do_GET(self):  # noqa: N802
            if not self._host_ok():
                self._send(403, b"forbidden host", "text/plain; charset=utf-8")
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/state":
                self._json({"ok": True, "state": app.state_view()})
                return
            if path == "/api/nodes":
                self._json({"ok": True, "nodes": app.nodes()})
                return
            if path == "/api/consist":
                pid = (parse_qs(parsed.query).get("id") or [""])[0]
                self._json({"ok": True, "consist": app.consist(pid), "state": app.state_view()})
                return
            name = _STATIC.get(path)
            if name is None:
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            if not name:
                self._send(204, b"", "image/x-icon")
                return
            target = (paths.UI / name).resolve()
            try:
                target.relative_to(paths.UI.resolve())
            except ValueError:
                self._send(403, b"forbidden", "text/plain; charset=utf-8")
                return
            try:
                data = target.read_bytes()
            except OSError:
                self._send(404, b"ui not built", "text/plain; charset=utf-8")
                return
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            self._send(200, data, ctype)

        # ── POST ──
        def do_POST(self):  # noqa: N802
            if not self._host_ok():
                self._send(403, b"forbidden host", "text/plain; charset=utf-8")
                return
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError("请求体必须是 JSON 对象")
            except (ValueError, UnicodeDecodeError) as e:
                self._fail("请求体不是合法 JSON：" + str(e)[:120], 400)
                return

            try:
                self._route(path, body)
            except ValueError as e:
                self._fail(str(e)[:200])
            except Exception as e:  # noqa: BLE001
                log.warning("动作 %s 失败: %s", path, e)
                self._fail("服务端出错：" + str(e)[:200], 500)

        def _route(self, path: str, body: dict) -> None:
            if path == "/api/sub":
                ok, note = app.import_sub(str(body.get("url") or ""), str(body.get("ua") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/kernel":
                # 前端发 {"on": bool}，脚本发 {"action": "start"|"stop"}，两种都认
                action = str(body.get("action") or "")
                if not action:
                    action = "stop" if _flag(body.get("on", True)) is False else "start"
                ok, note = app.kernel_stop() if action == "stop" else app.kernel_start()
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/node":
                ok, note = app.select_node(str(body.get("name") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/profile":
                patch = body.get("profile") if isinstance(body.get("profile"), dict) else body
                ok, note = app.save_profile(patch)
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/profile/delete":
                ok, note = app.delete_profile(str(body.get("id") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/lock":
                ok, note = app.lock(str(body.get("id") or ""), str(body.get("ip") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/unlock":
                ok, note = app.unlock(str(body.get("id") or ""), str(body.get("why") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/build":
                ok, note = app.build_exitmap()
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/consist":
                return self._json({"ok": True, "consist": app.consist(str(body.get("id") or "")),
                                   "state": app.state_view()})
            if path == "/api/consist/apply":
                action = str(body.get("action") or "")
                if action not in ("align_tz", "restore_tz"):
                    return self._fail("action 只能是 align_tz / restore_tz")
                ok, note = app.consist_apply(action, str(body.get("id") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/view":
                ok, note = app.set_view(str(body.get("view") or ""))
                return self._ok(note) if ok else self._fail(note)
            if path == "/api/sticky":
                ok, note = app.set_sticky(_flag(body.get("on", True)))
                return self._ok(note) if ok else self._fail(note)
            self._fail("没有这个接口：" + path, 404)

    return Handler


def serve(app, host: str = "127.0.0.1", port: int = 0, open_browser: bool = True):
    """起界面服务。端口被占就换一个随机的，并把结果写回设置。

    固定端口在别人机器上经常撞（Windows 会报 WinError 10013，看起来像权限问题），
    对一个「双击就能用」的软件来说，起不来比换个端口难看得多。
    """
    want = int(port or (app.settings.get("ui_port") or 7900))
    try:
        httpd = ThreadingHTTPServer((host, want), _make_handler(app))
    except OSError as e:
        log.warning("界面端口 %d 用不了（%s），改用随机端口", want, e)
        httpd = ThreadingHTTPServer((host, 0), _make_handler(app))
    httpd.daemon_threads = True
    real = int(httpd.server_address[1])
    if real != want:
        try:
            app.settings["ui_port"] = real
            app.settings.save()
        except Exception:  # noqa: BLE001
            pass
    port = real
    url = "http://" + host + ":" + str(port) + "/"
    log.info("界面在 %s", url)
    print("Moor 界面：", url, flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    return httpd, url


__all__ = ["serve"]
