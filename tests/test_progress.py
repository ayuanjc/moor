# -*- coding: utf-8 -*-
"""进度条与防呆。

两件事都属于「界面看着没错、用起来很烦」的一类：
- 进度只有「第几个/共几个」，人只能盯着数字猜还要多久；
- 按钮点了没反应、或者点了才告诉你要先做别的事，等于让人自己试错。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, paths, purity, settings as settings_mod
from moor.app import App, progress_of


class ProgressOfTest(unittest.TestCase):
    def test_nothing_done_yet_has_no_eta(self):
        out = progress_of(0, 10, 100.0, 105.0)
        self.assertEqual(out["percent"], 0)
        self.assertEqual(out["elapsed_s"], 5)
        self.assertEqual(out["eta_s"], 0)      # 没有样本就不估，不编数字

    def test_halfway_estimates_from_average_speed(self):
        out = progress_of(5, 10, 100.0, 120.0)
        self.assertEqual(out["percent"], 50)
        self.assertEqual(out["elapsed_s"], 20)
        self.assertEqual(out["eta_s"], 20)

    def test_finished_has_no_eta(self):
        out = progress_of(10, 10, 100.0, 141.0)
        self.assertEqual(out["percent"], 100)
        self.assertEqual(out["eta_s"], 0)

    def test_unknown_total_is_zero_percent(self):
        out = progress_of(3, 0, 100.0, 110.0)
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["percent"], 0)
        self.assertEqual(out["eta_s"], 0)

    def test_done_is_clamped_to_total(self):
        out = progress_of(12, 10, 100.0, 110.0)
        self.assertEqual(out["done"], 10)
        self.assertEqual(out["percent"], 100)

    def test_without_a_start_time_there_is_no_clock(self):
        out = progress_of(2, 8, 0.0, 110.0)
        self.assertEqual(out["elapsed_s"], 0)
        self.assertEqual(out["eta_s"], 0)

    def test_now_defaults_to_now(self):
        out = progress_of(1, 4, 1.0)
        self.assertEqual(set(out), {"done", "total", "percent", "elapsed_s", "eta_s"})
        self.assertEqual(out["percent"], 25)


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1", "MOOR_NO_TRAY": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps({
            "version": 1, "built_at": 1764320000, "nodes_ok": 1,
            "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1"]}},
            "node_map": {"SG-1": "1.1.1.1"}, "failed": {},
        }), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class StateFieldsTest(Harness):
    def test_progress_carries_percent_and_clock(self):
        st = self.app.state_view()
        mp = st["exitmap"]["progress"]
        for key in ("done", "total", "percent", "elapsed_s", "eta_s"):
            self.assertIn(key, mp)
        self.assertIn("stage", mp)          # sticky 原来的字段不能被覆盖掉
        pp = st["purity"]["progress"]
        for key in ("done", "total", "percent", "elapsed_s", "eta_s", "ip"):
            self.assertIn(key, pp)

    def test_last_error_is_exposed_even_when_empty(self):
        st = self.app.state_view()
        self.assertEqual(st["exitmap"]["last_error"], "")
        self.assertEqual(st["exitmap"]["last_error_at"], 0)
        self.assertEqual(st["purity"]["error"], "")

    def test_running_build_reports_a_clock(self):
        self.app._build_started = 1000.0
        self.app.sticky._progress = (2, 8, "SG-1", "1.1.1.1")
        with mock.patch("moor.app.time.time", return_value=1040.0):
            st = self.app.state_view()
        mp = st["exitmap"]["progress"]
        self.assertEqual(mp["percent"], 25)
        self.assertEqual(mp["elapsed_s"], 40)
        self.assertEqual(mp["eta_s"], 120)


class GuardTest(Harness):
    def test_refuses_while_another_build_runs(self):
        with mock.patch.object(type(self.app.sticky), "building", new_callable=mock.PropertyMock,
                               return_value=True):
            ok, why = self.app.build_exitmap()
        self.assertFalse(ok)
        self.assertIn("正在重建", why)

    def test_refuses_when_the_kernel_is_missing(self):
        with mock.patch.object(paths, "MIHOMO", Path(self.tmp.name) / "nope.exe"):
            ok, why = self.app.build_exitmap()
        self.assertFalse(ok)
        self.assertIn("找不到内核", why)

    def test_refuses_without_nodes(self):
        # 内核必须"存在"，否则先撞到"找不到内核"那条守门（CI 上没有 bin/）
        fake = Path(self.tmp.name) / "mihomo.exe"
        fake.write_bytes(b"")
        with mock.patch.object(paths, "MIHOMO", fake):
            self.app.nodes = lambda: []
            ok, why = self.app.build_exitmap()
        self.assertFalse(ok)
        self.assertIn("先导入订阅", why)

    def test_starts_a_thread_and_marks_the_clock(self):
        started = {}

        class FakeThread:
            def __init__(self, target=None, args=(), name="", daemon=False):
                started["target"] = target
                started["args"] = args
                started["name"] = name

            def start(self):
                started["started"] = True

        self.app.nodes = lambda: ["SG-1"]
        with mock.patch.object(paths, "MIHOMO", Path(__file__)), \
                mock.patch("moor.app.threading.Thread", FakeThread):
            ok, why = self.app.build_exitmap()
        self.assertTrue(ok, why)
        self.assertTrue(started["started"])
        self.assertEqual(started["name"], "moor-exitmap")
        self.assertEqual(started["args"], (["SG-1"], self.app.settings.get("main_group") or "出口"))
        self.assertGreater(self.app._build_started, 0)


class RunTest(Harness):
    def test_busy_kernel_is_reported_not_silently_dropped(self):
        notes = []
        self.app._notify = lambda title, msg="": notes.append(title)
        self.app._claim_work = lambda timeout=0: False
        released = []
        self.app._release_work = lambda: released.append(1)
        self.app._build_exitmap_run(["SG-1"], "出口")
        self.assertIn("占用", self.app._build_error)
        self.assertGreater(self.app._build_error_at, 0)
        self.assertEqual(released, [])          # 没抢到就不能放别人的椅子
        self.assertTrue(notes)

    def test_rebuild_failure_keeps_the_reason(self):
        self.app._claim_work = lambda timeout=0: True
        self.app._release_work = lambda: None
        self.app.sticky.rebuild = lambda *a, **k: {"ok": False, "error": "切换失败"}
        self.app._build_exitmap_run(["SG-1"], "出口")
        self.assertEqual(self.app._build_error, "切换失败")
        self.assertGreater(self.app._build_error_at, 0)
        self.assertEqual(self.app._build_started, 0.0)

    def test_success_measures_purity_and_applies(self):
        applied = []
        self.app._claim_work = lambda timeout=0: True
        self.app._release_work = lambda: None
        self.app.sticky.rebuild = lambda *a, **k: {"ok": True, "exitmap": {"exits": {"1.1.1.1": {}}}}
        self.app._measure_purity_sync = lambda **k: {"scored": 1}
        self.app.apply = lambda why="": applied.append(why)
        self.app._build_exitmap_run(["SG-1"], "出口")
        self.assertEqual(self.app._build_error, "")
        self.assertEqual(applied, ["画像"])
        self.assertEqual(self.app._build_started, 0.0)
        self.assertEqual(self.app._memo, (0.0, None))


class UISourceTest(unittest.TestCase):
    """界面是字符串拼出来的，只能对源码断言：这几条防呆一旦被删，行为就退回去。"""

    def read(self, name: str) -> str:
        return (paths.ROOT / "ui" / name).read_text(encoding="utf-8")

    def test_progress_bar_exists(self):
        js = self.read("app.js")
        self.assertIn("function progressBox", js)
        self.assertIn("progBar", js)
        self.assertIn("aria-valuenow", js)
        self.assertIn("剩余时间还在估", js)

    def test_build_and_purity_are_guarded(self):
        js = self.read("app.js")
        self.assertIn("画像正在重建 —— 等这一轮跑完再点", js)
        self.assertIn("先导入一条订阅 —— 没有节点就没法测绘", js)
        self.assertIn("先重建出口画像 —— 没有出口就没有可评分的目标", js)
        self.assertIn("内核没启动，先启动内核再测绘", js)
        self.assertIn("这个 IP 就是主出口", js)
        self.assertIn("旧画像会失真", js)

    def test_style_and_translations(self):
        css = self.read("app.css")
        self.assertIn(".progBar i", css)
        i18n = self.read("i18n.js")
        self.assertIn('"正在测绘出口"', i18n)
        self.assertIn("done $1 / $2", i18n)
        self.assertIn("Last build failed", i18n)


if __name__ == "__main__":
    unittest.main()
