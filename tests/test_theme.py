# -*- coding: utf-8 -*-
"""外观：theme 只有 auto / light / dark 三值，其余一律按 auto 处理。

这里不测 CSS（CSS 没有单测），只测三件事：设置层怎么收敛、App 层怎么拒绝、
state 里吐出来的到底是哪个值 —— 前端 applyTheme 拿到的必须是这三个之一。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, purity, settings as settings_mod
from moor.app import App

EXITMAP = {"version": 1, "built_at": 0, "group": "出口", "nodes_total": 0, "nodes_ok": 0,
           "exits": {}, "node_map": {}, "failed": {}}


class SettingsCoerce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.patch = mock.patch.object(settings_mod, "SETTINGS", self.path)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_default_is_auto(self):
        self.assertEqual(settings_mod.Settings(self.path).get("theme"), "auto")

    def test_set_keeps_a_string(self):
        s = settings_mod.Settings(self.path)
        self.assertEqual(s.set(theme="dark"), [])
        self.assertEqual(s.get("theme"), "dark")
        # 落到磁盘上才算真的记住
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["theme"], "dark")

    def test_non_string_is_flagged(self):
        # settings 层只按类型收敛：1 -> "1" 并记一笔 fixed；
        # "1" 不是合法外观，到 state_view 才被按 auto 处理。
        self.path.write_text(json.dumps({"theme": 1}), encoding="utf-8")
        s = settings_mod.Settings(self.path)
        self.assertEqual(s.get("theme"), "1")
        self.assertIn("theme", s.fixed)

    def test_unknown_string_survives_settings_but_not_state(self):
        # settings 层不认识取值语义，只认类型：脏字符串照样存下去，
        # 由 App.state_view 收敛成 auto —— 两层各管各的，别越界。
        s = settings_mod.Settings(self.path)
        s.set(theme="purple")
        self.assertEqual(s.get("theme"), "purple")


class AppTheme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", self.root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", self.root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", self.root / "ai_accounts.json"),
            mock.patch.object(purity, "CACHE", self.root / "purity.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps(EXITMAP), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def saved(self):
        return json.loads((self.root / "settings.json").read_text(encoding="utf-8"))

    def test_state_exposes_theme(self):
        st = self.app.state_view()
        self.assertEqual(st["settings"]["theme"], "auto")

    def test_set_theme_persists(self):
        ok, note = self.app.set_theme("dark")
        self.assertTrue(ok, note)
        self.assertEqual(self.app.settings.get("theme"), "dark")
        self.assertEqual(self.saved()["theme"], "dark")
        self.assertEqual(self.app.state_view()["settings"]["theme"], "dark")

    def test_set_theme_normalises_case_and_space(self):
        self.app.set_theme("  LIGHT ")
        self.assertEqual(self.app.settings.get("theme"), "light")

    def test_rejects_unknown(self):
        ok, note = self.app.set_theme("purple")
        self.assertFalse(ok)
        self.assertIn("auto", note)      # 提示里把三个合法值说清楚
        self.assertEqual(self.app.settings.get("theme"), "auto")

    def test_rejects_empty(self):
        ok, _ = self.app.set_theme("")
        self.assertFalse(ok)
        self.assertEqual(self.app.settings.get("theme"), "auto")

    def test_state_sanitises_hand_edited_value(self):
        # 用户手改 settings.json 写成 purple：界面不能收到第三个值
        self.app.settings["theme"] = "purple"
        self.assertEqual(self.app.state_view()["settings"]["theme"], "auto")

    def test_state_cache_is_invalidated(self):
        # state 是整份缓存（默认 1.2 秒）：不失效的话写接口回的 state 还是旧主题，
        # 界面刚切到深色就被拽回自动。
        self.assertEqual(self.app.state_view()["settings"]["theme"], "auto")
        self.app.set_theme("dark")
        self.assertEqual(self.app.state_view()["settings"]["theme"], "dark")
        self.app.set_theme("light")
        self.assertEqual(self.app.state_view()["settings"]["theme"], "light")

    def test_theme_does_not_touch_config(self):
        # 外观只影响界面：不许触发 apply（那会重写 config.yaml）
        with mock.patch.object(type(self.app), "apply") as spy:
            self.app.set_theme("dark")
        spy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
