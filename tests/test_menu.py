"""自绘托盘菜单（moor/menu.py）与 Tray 的接线。

不弹真菜单：测版面计算、行表映射、回退路径的选择逻辑，
以及"画不出来要退回系统菜单"这条底线。
"""
from __future__ import annotations

import pathlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from moor import menu, tray  # noqa: E402  # noqa: E402

ROWS = [("open", "打开界面", "window"),
        ("dir", "打开数据目录", "folder"),
        None,
        ("quit", "退出 Moor", "power")]


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.m = menu.TrayMenu(ROWS, title="Moor 0.3.1", subtitle="内核运行中")

    def test_row_zero_is_head(self):
        self.assertEqual(self.m._row(0), "head")

    def test_rows_are_one_based(self):
        self.assertEqual(self.m._row(1), ROWS[0])
        self.assertIsNone(self.m._row(3))
        self.assertEqual(self.m._row(4), ROWS[3])

    def test_out_of_range_is_none(self):
        self.assertIsNone(self.m._row(99))
        self.assertIsNone(self.m._row(-1))

    def test_heights(self):
        self.assertEqual(self.m._height(0), menu.HEAD_H)
        self.assertEqual(self.m._height(1), menu.ROW_H)
        self.assertEqual(self.m._height(3), menu.SEP_H)

    def test_heights_scale_with_dpi(self):
        self.m._scale = 1.5
        self.assertEqual(self.m._height(0), int(round(menu.HEAD_H * 1.5)))
        self.assertEqual(self.m._height(1), int(round(menu.ROW_H * 1.5)))

    def test_ids_cover_rows(self):
        self.assertEqual(self.m._ids(), [1, 2, 3, 4])

    def test_colors_follow_system_theme(self):
        with mock.patch.object(menu, "_dark", return_value=True):
            self.assertIs(menu.TrayMenu(ROWS)._colors, menu.DARK)
        with mock.patch.object(menu, "_dark", return_value=False):
            self.assertIs(menu.TrayMenu(ROWS)._colors, menu.LIGHT)

    def test_dark_returns_bool(self):
        self.assertIsInstance(menu._dark(), bool)


class NonWindowsTest(unittest.TestCase):
    def test_show_returns_empty(self):
        with mock.patch.object(menu, "IS_WIN", False):
            self.assertEqual(menu.TrayMenu(ROWS).show(0, 0, 0), "")

    def test_handle_declines(self):
        with mock.patch.object(menu, "IS_WIN", False):
            self.assertFalse(menu.TrayMenu(ROWS).handle(menu.WM_DRAWITEM, 0))


class FakeUser32:
    """只回放菜单相关的四个调用，够验证 id → key 的映射。"""

    MF_OWNERDRAW = menu.MF_OWNERDRAW
    MF_SEPARATOR = menu.MF_SEPARATOR

    def __init__(self, cmd=0):
        self.cmd = cmd
        self.appended = []
        self.destroyed = 0
        self.tracked = 0

    def CreatePopupMenu(self):
        return 1

    def AppendMenuW(self, hmenu, flags, uid, text):
        self.appended.append((flags, uid, text))
        return True

    def DestroyMenu(self, hmenu):
        self.destroyed += 1
        return True

    def TrackPopupMenu(self, *a):
        self.tracked += 1
        return self.cmd

    def SetForegroundWindow(self, hwnd):
        return True

    def PostMessageW(self, *a):
        return True

    def GetDpiForWindow(self, hwnd):
        return 96

    def GetCursorPos(self, ptr):
        return True


@unittest.skipUnless(menu.IS_WIN, "只有 Windows 上才有 wintypes/POINT")
class ShowMapTest(unittest.TestCase):
    def test_owner_draw_menu_ids(self):
        fake = FakeUser32(cmd=1)
        m = menu.TrayMenu(ROWS)
        with mock.patch.object(menu, "USER32", fake):
            key = m._show(0, 10, 10)
        self.assertEqual(key, "open")
        # 第一项是标题行（id 0），后面按 1..N 发 id
        self.assertEqual([uid for _, uid, _ in fake.appended], [0, 1, 2, 3, 4])
        self.assertTrue(all(f & menu.MF_OWNERDRAW for f, _, _ in fake.appended))
        self.assertEqual(fake.destroyed, 1)

    def test_click_on_header_returns_empty(self):
        fake = FakeUser32(cmd=0)
        with mock.patch.object(menu, "USER32", fake):
            self.assertEqual(menu.TrayMenu(ROWS)._show(0, 1, 1), "")

    def test_out_of_range_command_returns_empty(self):
        fake = FakeUser32(cmd=42)
        with mock.patch.object(menu, "USER32", fake):
            self.assertEqual(menu.TrayMenu(ROWS)._show(0, 1, 1), "")

    def test_plain_fallback_uses_separator(self):
        fake = FakeUser32(cmd=4)
        with mock.patch.object(menu, "USER32", fake):
            key = menu.TrayMenu(ROWS)._show_plain(0, 1, 1)
        self.assertEqual(key, "quit")
        self.assertIn(menu.MF_SEPARATOR, [f for f, _, _ in fake.appended])
        texts = [t for f, _, t in fake.appended if not f & menu.MF_SEPARATOR]
        self.assertEqual(texts, ["打开界面", "打开数据目录", "退出 Moor"])

    def test_show_falls_back_when_owner_draw_breaks(self):
        fake = FakeUser32(cmd=4)
        m = menu.TrayMenu(ROWS)
        with mock.patch.object(menu, "USER32", fake), \
                mock.patch.object(m, "_show", side_effect=RuntimeError("gdi broke")):
            self.assertEqual(m.show(0, 1, 1), "quit")


class TrayRowsTest(unittest.TestCase):
    def test_rows(self):
        keys = [r[0] if r else None for r in tray.Tray()._rows()]
        self.assertEqual(keys, ["open", "dir", None, "quit"])

    def test_subtitle_uses_status_callable(self):
        t = tray.Tray(status=lambda: "内核运行中 · 2 个账号")
        self.assertEqual(t._subtitle(), "内核运行中 · 2 个账号")

    def test_subtitle_falls_back_to_tip(self):
        self.assertEqual(tray.Tray(tip="Moor 提示")._subtitle(), "Moor 提示")

    def test_subtitle_survives_exception(self):
        def boom():
            raise RuntimeError("no state")

        self.assertEqual(tray.Tray(status=boom)._subtitle(), "")

    def test_menu_returns_when_key_empty(self):
        t = tray.Tray()
        t._hwnd = 0
        with mock.patch.object(tray, "TrayMenu") as fake_cls:
            fake_cls.return_value.show.return_value = ""
            t._menu()      # 点了外面：什么都不该发生
        self.assertTrue(fake_cls.called)

    def test_menu_dispatches_quit(self):
        t = tray.Tray()
        t._hwnd = 0
        t._close = mock.Mock()
        with mock.patch.object(tray, "TrayMenu") as fake_cls:
            fake_cls.return_value.show.return_value = "quit"
            t._menu()
        self.assertTrue(t._close.called)

    def test_menu_passes_cursor_position(self):
        t = tray.Tray()
        t._hwnd = 0
        with mock.patch.object(tray, "TrayMenu") as fake_cls, \
                mock.patch.object(tray, "_cursor_pos", return_value=(120, 340)):
            fake_cls.return_value.show.return_value = ""
            t._menu()
        fake_cls.return_value.show.assert_called_once_with(0, 120, 340)

    def test_menu_survives_show_error(self):
        t = tray.Tray()
        t._hwnd = 0
        t._close = mock.Mock()
        with mock.patch.object(tray, "TrayMenu") as fake_cls:
            fake_cls.return_value.show.side_effect = OSError("gdi 挂了")
            t._menu()      # 不该抛，也不该误触发任何动作
        self.assertFalse(t._close.called)

    def test_legacy_menu_noop_off_windows(self):
        t = tray.Tray()
        with mock.patch.object(tray, "IS_WIN", False):
            t._menu_legacy()   # POSIX 上没有 USER32，直接返回


class CursorPosTest(unittest.TestCase):
    """`_cursor_pos()` 是唯一碰 wintypes 的地方 —— CI 在 macOS 上跑到过 NameError。"""

    def test_returns_pair(self):
        xy = tray._cursor_pos()
        self.assertEqual(len(xy), 2)
        self.assertTrue(all(isinstance(v, int) for v in xy))

    def test_zero_off_windows(self):
        with mock.patch.object(tray, "IS_WIN", False):
            self.assertEqual(tray._cursor_pos(), (0, 0))

    def test_no_module_level_wintypes(self):
        src = pathlib.Path(tray.__file__).read_text(encoding="utf-8")
        for line in src.splitlines():
            if line.startswith("from ctypes import wintypes") or line.startswith("import wintypes"):
                self.fail("wintypes 不能在模块顶层导入：" + line)


if __name__ == "__main__":
    unittest.main()
