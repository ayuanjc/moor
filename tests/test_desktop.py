"""原生窗口（moor/desktop.py）与 run.py 的接线。

不真开 WebView：把假 webview 模块塞进 sys.modules，验证的是"怎么用它"，
不是 WebView2 本身。真窗口的冒烟在 tools/ 之外人工做（见 docs/交接说明.md §6.15）。
"""
from __future__ import annotations

import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from moor import desktop  # noqa: E402


class FakeEvent:
    def __init__(self) -> None:
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def fire(self):
        for fn in list(self.handlers):
            fn()


class FakeWindow:
    def __init__(self) -> None:
        self.events = types.SimpleNamespace(closed=FakeEvent())
        self.calls = []
        self.on_top = False
        self.destroyed = 0

    def show(self):
        self.calls.append("show")

    def restore(self):
        self.calls.append("restore")

    def destroy(self):
        self.destroyed += 1
        self.calls.append("destroy")


class FakeWebview(types.ModuleType):
    def __init__(self, window=None, start_error=None) -> None:
        super().__init__("webview")
        self.window = window if window is not None else FakeWindow()
        self.start_error = start_error
        self.create_calls = []
        self.start_calls = []
        self.create_error = None

    def create_window(self, title, **kw):
        self.create_calls.append((title, kw))
        if self.create_error is not None:
            raise self.create_error
        return self.window

    def start(self, **kw):
        self.start_calls.append(kw)
        if self.start_error is not None and len(self.start_calls) == 1:
            raise self.start_error   # 只失败第一次：验证 TypeError 回退那条路


def with_webview(fake, fn):
    with mock.patch.dict(sys.modules, {"webview": fake}):
        return fn()


class AvailableTest(unittest.TestCase):
    def test_true_when_importable(self):
        self.assertTrue(with_webview(FakeWebview(), desktop.available))

    def test_false_when_import_fails(self):
        with mock.patch.dict(sys.modules, {"webview": None}):
            self.assertFalse(desktop.available())

    def test_forced_browser_by_env(self):
        with mock.patch.dict(os.environ, {"MOOR_BROWSER": "1"}):
            self.assertFalse(with_webview(FakeWebview(), desktop.available))


class OpenTest(unittest.TestCase):
    def test_open_builds_window(self):
        fake = FakeWebview()
        win = desktop.Window("http://127.0.0.1:7911/")
        self.assertTrue(with_webview(fake, win.open))
        title, kw = fake.create_calls[0]
        self.assertIn("Moor", title)
        self.assertEqual(kw["url"], "http://127.0.0.1:7911/")
        self.assertEqual((kw["width"], kw["height"]), desktop.SIZE)
        self.assertEqual(kw["min_size"], desktop.MIN_SIZE)
        self.assertFalse(kw["confirm_close"])
        self.assertEqual(len(fake.window.events.closed.handlers), 1)

    def test_open_fails_when_create_raises(self):
        fake = FakeWebview()
        fake.create_error = RuntimeError("no webview2")
        win = desktop.Window("http://127.0.0.1:7911/")
        self.assertFalse(with_webview(fake, win.open))
        self.assertFalse(win.closed)

    def test_open_fails_without_module(self):
        win = desktop.Window("http://x/")
        with mock.patch.dict(sys.modules, {"webview": None}):
            self.assertFalse(win.open())


class RunTest(unittest.TestCase):
    def test_run_keeps_storage_and_skips_private_mode(self):
        fake = FakeWebview()
        win = desktop.Window("http://x/")
        with mock.patch.object(desktop.paths, "DATA", Path("/tmp")):
            with mock.patch.object(desktop.Window, "_store", return_value=Path("/tmp/wv")):
                win._wv = fake
                win.run()
        kw = fake.start_calls[0]
        self.assertFalse(kw["private_mode"])
        self.assertEqual(kw["storage_path"], str(Path("/tmp/wv")))

    def test_run_falls_back_on_type_error(self):
        fake = FakeWebview(start_error=TypeError("unexpected keyword"))
        win = desktop.Window("http://x/")
        win._wv = fake
        with mock.patch.object(desktop.Window, "_store", return_value=None):
            win.run()
        self.assertEqual(len(fake.start_calls), 2)
        self.assertFalse(fake.start_calls[0]["private_mode"])
        self.assertEqual(fake.start_calls[1], {})   # 退回无参：老版本也能起

    def test_run_without_window_is_noop(self):
        win = desktop.Window("http://x/")
        win.run()          # 不该抛

    def test_icon_passed_when_present(self):
        fake = FakeWebview()
        win = desktop.Window("http://x/")
        win._wv = fake
        with mock.patch.object(desktop.Window, "_store", return_value=None), \
                mock.patch.object(desktop.Window, "_icon", return_value="C:/x/moor.ico"):
            win.run()
        self.assertEqual(fake.start_calls[0]["icon"], "C:/x/moor.ico")


class ShowCloseTest(unittest.TestCase):
    def test_show_calls_show_and_restore(self):
        fake = FakeWebview()
        win = desktop.Window("http://x/")
        with_webview(fake, win.open)
        self.assertTrue(win.show())
        self.assertEqual(fake.window.calls, ["show", "restore"])

    def test_show_without_window(self):
        self.assertFalse(desktop.Window("http://x/").show())

    def test_close_is_idempotent(self):
        fake = FakeWebview()
        win = desktop.Window("http://x/")
        with_webview(fake, win.open)
        win.close()
        win.close()
        self.assertEqual(fake.window.destroyed, 1)
        self.assertTrue(win.closed)

    def test_close_before_open_is_noop(self):
        win = desktop.Window("http://x/")
        win.close()
        self.assertTrue(win.closed)

    def test_closed_event_fires_callback_once(self):
        fake = FakeWebview()
        hits = []
        win = desktop.Window("http://x/", on_closed=lambda: hits.append(1))
        with_webview(fake, win.open)
        fake.window.events.closed.fire()
        fake.window.events.closed.fire()
        self.assertEqual(hits, [1])
        self.assertTrue(win.closed)

    def test_callback_error_is_swallowed(self):
        fake = FakeWebview()

        def boom():
            raise RuntimeError("x")

        win = desktop.Window("http://x/", on_closed=boom)
        with_webview(fake, win.open)
        fake.window.events.closed.fire()   # 不该抛
        self.assertTrue(win.closed)


class StoreTest(unittest.TestCase):
    def test_store_returns_none_when_unwritable(self):
        with mock.patch.object(desktop.paths, "DATA", Path("/nonexistent/x/y")):
            with mock.patch.object(Path, "mkdir", side_effect=OSError("ro")):
                self.assertIsNone(desktop.Window("http://x/")._store())

    def test_store_creates_dir(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(desktop.paths, "DATA", Path(tmp)):
                got = desktop.Window("http://x/")._store()
                self.assertEqual(got, Path(tmp) / "webview")
                self.assertTrue(got.is_dir())


class IconTest(unittest.TestCase):
    def test_icon_path_when_asset_exists(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "assets").mkdir()
            (Path(tmp) / "assets" / desktop.ICON).write_bytes(b"x")
            with mock.patch.object(desktop.paths, "ROOT", Path(tmp)):
                self.assertTrue(desktop.Window("http://x/")._icon().endswith(desktop.ICON))

    def test_icon_none_when_missing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(desktop.paths, "ROOT", Path(tmp)):
                self.assertIsNone(desktop.Window("http://x/")._icon())


class RunPyWiringTest(unittest.TestCase):
    """run.py 的结构断言：窗口优先、退出路径共用一条。"""

    def setUp(self):
        self.src = (ROOT / "run.py").read_text(encoding="utf-8")

    def test_window_only_when_not_quiet(self):
        self.assertIn("want_window", self.src)
        self.assertIn("desktop.available()", self.src)
        self.assertIn("open_browser=not quiet and not want_window", self.src)

    def test_quit_closes_window(self):
        self.assertIn("window.close()", self.src)
        self.assertIn("httpd.shutdown()", self.src)

    def test_focus_targets_window(self):
        self.assertIn("app.ui_focus", self.src)
        self.assertIn("on_open=", self.src)

    def test_http_runs_in_thread_when_windowed(self):
        self.assertIn("moor-http", self.src)
        self.assertIn("window.run()", self.src)


if __name__ == "__main__":
    unittest.main()
