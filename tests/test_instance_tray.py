# -*- coding: utf-8 -*-
"""单实例与托盘：这两块一坏就是「双击没反应」或者「关不掉」，得有用例兜着。

托盘的图标**故意不在用例里装**：跑一次测试就往用户通知区域丢一个图标太脏了。
这里只验结构布局、图标句柄、窗口类与消息循环 —— 真装图标用 tools/tray_smoke.py。
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from moor import singleinstance

IS_WIN = sys.platform == "win32"


class SingleInstanceTest(unittest.TestCase):
    def setUp(self):
        self.name = "MoorTest-%d-%d" % (os.getpid(), id(self))
        self.a = singleinstance.Instance(self.name)

    def tearDown(self):
        self.a.release()

    def test_second_acquire_is_refused(self):
        self.assertTrue(self.a.acquire())
        b = singleinstance.Instance(self.name)
        self.assertFalse(b.acquire())
        b.release()                    # 没抢到也要能安全 release
        self.assertTrue(self.a.held)

    def test_release_allows_reacquire(self):
        self.assertTrue(self.a.acquire())
        self.a.release()
        self.assertFalse(self.a.held)
        c = singleinstance.Instance(self.name)
        self.assertTrue(c.acquire())
        c.release()

    def test_release_is_idempotent(self):
        self.a.release()
        self.a.release()

    def test_name_follows_data_dir(self):
        self.assertTrue(singleinstance.default_name().startswith("Moor-"))
        self.assertEqual(singleinstance.default_name(), singleinstance.default_name())


def _serve(payload: dict):
    """起一个只在 127.0.0.1 上回固定 JSON 的小服务，用来骗探测函数。"""
    body = json.dumps(payload).encode("utf-8")

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            return

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class BrowserProbe(unittest.TestCase):
    def test_dead_port_returns_empty(self):
        # 9 号端口（discard）通常没人监听；有防火墙也就是超时，两种都必须安静地回空串
        self.assertEqual(singleinstance.browser_url(9, timeout=0.4), "")

    def test_non_moor_json_is_rejected(self):
        srv = _serve({"ok": True, "hello": "not moor"})
        try:
            self.assertEqual(singleinstance.browser_url(srv.server_address[1], timeout=2.0), "")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_moor_state_is_accepted(self):
        srv = _serve({"ok": True, "state": {"version": "0.2.0"}})
        try:
            port = srv.server_address[1]
            self.assertEqual(singleinstance.browser_url(port, timeout=2.0),
                             "http://127.0.0.1:%d/" % port)
        finally:
            srv.shutdown()
            srv.server_close()


@unittest.skipUnless(IS_WIN, "托盘是 Windows 专用实现")
class TrayWiring(unittest.TestCase):
    def test_notify_data_layout(self):
        """cbSize 必须正好等于 sizeof。布局算错时 Shell_NotifyIcon 只会静默失败，
        所以这个数字得钉死：976 是 x64 的 Vista+ 布局，956 是 x86。"""
        from moor import tray

        expected = 976 if ctypes.sizeof(ctypes.c_void_p) == 8 else 956
        self.assertEqual(ctypes.sizeof(tray.NOTIFYICONDATAW), expected)

    def test_icon_handle_loads(self):
        from moor import tray

        self.assertNotEqual(tray.Tray()._load_icon(), 0)

    def test_notify_before_start_is_noop(self):
        from moor import tray

        self.assertFalse(tray.Tray().notify("标题", "正文"))

    def test_env_switch_disables_tray(self):
        from moor import tray

        os.environ["MOOR_NO_TRAY"] = "1"
        try:
            self.assertFalse(tray.Tray().start(1.0))
        finally:
            os.environ.pop("MOOR_NO_TRAY", None)

    def test_window_lifecycle_without_icon(self):
        """只建窗口、不装图标：验证窗口类、消息循环、清理都能干净起停，
        屏幕上不出现任何东西。"""
        from moor import tray

        class NoIcon(tray.Tray):
            def _add_icon(self):
                return True

        t = NoIcon(url="")
        self.assertTrue(t.start(3.0))
        self.assertTrue(t.ok)
        t.stop()
        self.assertTrue(t.wait_closed(3.0))

    def test_menu_ids_are_distinct(self):
        from moor import tray

        ids = {tray.Tray.ID_OPEN, tray.Tray.ID_DIR, tray.Tray.ID_QUIT}
        self.assertEqual(len(ids), 3)

    def test_double_click_opens_one_tab(self):
        """双击的原始消息是 DOWN/UP/DBLCLK，两个消息都会进 open_ui —— 不去抖
        就一次双击开两三个标签页。"""
        from moor import tray

        t = tray.Tray(url="http://127.0.0.1:7911/")
        opened = []
        with mock.patch.object(tray.webbrowser, "open",
                               side_effect=lambda u: opened.append(u)):
            t.open_ui()
            t.open_ui()
            t._last_open -= t.OPEN_DEBOUNCE_S + 0.01   # 过了去抖窗口就该能再开
            t.open_ui()
        self.assertEqual(len(opened), 2)

    def test_taskbar_created_readds_icon(self):
        """Explorer 重启会把图标清掉；不听 TaskbarCreated 就再也回不来。"""
        from moor import tray

        t = tray.Tray()
        calls = []
        t._add_icon = lambda: calls.append(1) or True
        t._taskbar_msg = 0xC0DE
        self.assertEqual(t._wndproc(0, 0xC0DE, 0, 0), 0)
        self.assertEqual(calls, [1])
        t._wndproc(0, 0x0001, 0, 0)      # 别的消息不能触发重装图标
        self.assertEqual(calls, [1])

    def test_open_debounce_window_is_short(self):
        from moor import tray

        self.assertTrue(0 < tray.Tray.OPEN_DEBOUNCE_S <= 2.0)


if __name__ == "__main__":
    unittest.main()
