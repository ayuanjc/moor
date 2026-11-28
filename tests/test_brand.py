# -*- coding: utf-8 -*-
"""品牌图标：窗口、任务栏、托盘必须是同一份，而不是各自捡现成的。

源码运行时窗口默认挂 python.exe 的图标、托盘默认拿 exe 图标 —— 两处都
会露出「这不是 Moor」。这里锁住三条：读图标优先 assets/、托盘先问 brand、
run.py 在窗口建出来后真的去换图标。
"""
from __future__ import annotations

import pathlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import brand, paths, tray as tray_mod


class FakeApi:
    """顶掉 user32：只记调用，不碰真窗口。"""

    def __init__(self, windows=(), fail_load=False, fail_set=False):
        self._windows = list(windows)
        self.fail_load = fail_load
        self.fail_set = fail_set
        self.loaded = []
        self.set = []

    def load_image(self, path, size):
        if self.fail_load:
            raise OSError("读不到")
        self.loaded.append((path, size))
        return 1000 + int(size)

    def windows(self):
        return list(self._windows)

    def set_icon(self, hwnd, kind, hicon):
        if self.fail_set:
            raise OSError("发不出去")
        self.set.append((hwnd, kind, hicon))


class IconPathTest(unittest.TestCase):
    def test_reads_the_asset_that_ships_with_the_repo(self):
        path = brand.icon_path()
        self.assertTrue(path)
        self.assertTrue(Path(path).is_file())
        self.assertTrue(path.endswith(".ico" if brand.IS_WIN else ".png"))

    def test_falls_back_to_the_other_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            name = brand.ICON_PNG if brand.IS_WIN else brand.ICON_ICO
            (root / "assets" / name).write_bytes(b"x")
            with mock.patch.object(paths, "ROOT", root):
                self.assertTrue(brand.icon_path().endswith(name))

    def test_no_assets_at_all_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "ROOT", Path(tmp)):
                self.assertEqual(brand.icon_path(), "")


class LoadHiconTest(unittest.TestCase):
    def test_loads_the_asset_at_the_requested_size(self):
        api = FakeApi()
        self.assertEqual(brand.load_hicon(32, api=api), 1032)
        self.assertEqual(api.loaded[0][1], 32)
        self.assertTrue(api.loaded[0][0].endswith(".ico" if brand.IS_WIN else ".png"))

    def test_missing_asset_is_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "ROOT", Path(tmp)):
                self.assertEqual(brand.load_hicon(32, api=FakeApi()), 0)

    def test_api_error_is_zero_not_an_exception(self):
        self.assertEqual(brand.load_hicon(32, api=FakeApi(fail_load=True)), 0)

    def test_off_windows_without_api_is_zero(self):
        with mock.patch.object(brand, "IS_WIN", False):
            self.assertEqual(brand.load_hicon(32), 0)


class ApplyWindowIconTest(unittest.TestCase):
    TITLE = "Moor — 一个账号一个出口"

    def test_sets_both_sizes_on_the_matching_window(self):
        api = FakeApi(windows=[(7, "别的窗口"), (42, self.TITLE)])
        self.assertTrue(brand.apply_window_icon(self.TITLE, timeout=0, api=api))
        self.assertEqual([c[0] for c in api.set], [42, 42])
        self.assertEqual([c[1] for c in api.set], [brand.ICON_BIG, brand.ICON_SMALL])
        self.assertEqual([c[2] for c in api.set], [1032, 1016])

    def test_prefix_match_also_counts(self):
        api = FakeApi(windows=[(9, self.TITLE + " · 详情")])
        self.assertTrue(brand.apply_window_icon(self.TITLE, timeout=0, api=api))

    def test_gives_up_when_no_window_matches(self):
        api = FakeApi(windows=[(7, "别的窗口")])
        self.assertFalse(brand.apply_window_icon(self.TITLE, timeout=0, api=api))
        self.assertEqual(api.set, [])

    def test_set_icon_error_is_reported_as_false(self):
        api = FakeApi(windows=[(42, self.TITLE)], fail_set=True)
        self.assertFalse(brand.apply_window_icon(self.TITLE, timeout=0, api=api))

    def test_off_windows_without_api_is_false(self):
        with mock.patch.object(brand, "IS_WIN", False):
            self.assertFalse(brand.apply_window_icon(self.TITLE, timeout=0))


class TrayUsesBrandTest(unittest.TestCase):
    def test_tray_prefers_the_brand_icon(self):
        t = tray_mod.Tray()
        with mock.patch.object(brand, "load_hicon", return_value=777):
            self.assertEqual(t._load_icon(), 777)

    def test_tray_still_works_when_brand_icon_is_missing(self):
        t = tray_mod.Tray()
        with mock.patch.object(brand, "load_hicon", return_value=0):
            self.assertNotEqual(t._load_icon(), 777)   # 退回 exe/系统图标，不能是 0 导致的空图标


class RunWiringTest(unittest.TestCase):
    def test_run_sets_the_taskbar_icon_after_the_window_opens(self):
        src = (pathlib.Path(__file__).resolve().parents[1] / "run.py").read_text(encoding="utf-8")
        self.assertIn("brand.apply_window_icon", src)
        self.assertIn("moor-icon", src)
        self.assertIn("from moor import brand", src)

    def test_desktop_and_tray_share_one_source_of_truth(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        desk = (root / "moor" / "desktop.py").read_text(encoding="utf-8")
        tray = (root / "moor" / "tray.py").read_text(encoding="utf-8")
        self.assertIn("brand.icon_path()", desk)
        self.assertIn("brand.load_hicon", tray)


if __name__ == "__main__":
    unittest.main()
