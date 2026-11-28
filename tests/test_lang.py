# -*- coding: utf-8 -*-
"""界面语言：lang 只有 auto / zh / en 三值，其余一律按 auto 处理。

三层各管各的：settings 存字符串、App 只认三个合法值并让 state 缓存失效、
界面的 applyLang 只决定用哪份字（中文原文 / ui/i18n.js 的英文壳）。
这里顺带守一件事：i18n.js 的字典不能被改坏 —— 键是整句中文，值不许为空。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, purity, settings as settings_mod
from moor.app import App

EXITMAP = {"version": 1, "built_at": 0, "group": "出口", "nodes_total": 0, "nodes_ok": 0,
           "exits": {}, "node_map": {}, "failed": {}}

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "ui" / "i18n.js"
APPJS = ROOT / "ui" / "app.js"
INDEX = ROOT / "ui" / "index.html"


def dictionary() -> dict:
    """从 ui/i18n.js 里把 EN 那份对象抠出来（不执行 JS，只配对花括号）。"""
    text = I18N.read_text(encoding="utf-8")
    start = text.index("var EN = {") + len("var EN = ")
    depth, i = 0, start
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    return json.loads(text[start:i + 1])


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
        self.assertEqual(settings_mod.Settings(self.path).get("lang"), "auto")

    def test_set_persists(self):
        s = settings_mod.Settings(self.path)
        self.assertEqual(s.set(lang="en"), [])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["lang"], "en")

    def test_non_string_is_flagged(self):
        # 设置层只按类型收敛：True -> "True" 并记一笔 fixed，
        # 它不是合法语言，到 state_view 才被按 auto 处理。
        self.path.write_text(json.dumps({"lang": True}), encoding="utf-8")
        s = settings_mod.Settings(self.path)
        self.assertEqual(s.get("lang"), "True")
        self.assertIn("lang", s.fixed)

    def test_unknown_string_survives_settings_but_not_state(self):
        s = settings_mod.Settings(self.path)
        s.set(lang="fr")
        self.assertEqual(s.get("lang"), "fr")


class AppLang(unittest.TestCase):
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

    def test_state_exposes_lang(self):
        self.assertEqual(self.app.state_view()["settings"]["lang"], "auto")

    def test_set_lang_persists(self):
        ok, note = self.app.set_lang("en")
        self.assertTrue(ok, note)
        self.assertEqual(self.saved()["lang"], "en")
        self.assertEqual(self.app.state_view()["settings"]["lang"], "en")

    def test_set_lang_normalises_case_and_space(self):
        self.app.set_lang("  ZH ")
        self.assertEqual(self.app.settings.get("lang"), "zh")

    def test_rejects_unknown(self):
        ok, note = self.app.set_lang("fr")
        self.assertFalse(ok)
        self.assertIn("auto", note)        # 提示里把三个合法值说清楚
        self.assertEqual(self.app.settings.get("lang"), "auto")

    def test_rejects_empty(self):
        ok, _ = self.app.set_lang("")
        self.assertFalse(ok)
        self.assertEqual(self.app.settings.get("lang"), "auto")

    def test_state_sanitises_hand_edited_value(self):
        self.app.settings["lang"] = "fr"
        self.assertEqual(self.app.state_view()["settings"]["lang"], "auto")

    def test_state_cache_is_invalidated(self):
        # 和外观同一条坑：state 是整份缓存，不失效的话切完语言界面还是旧的
        self.assertEqual(self.app.state_view()["settings"]["lang"], "auto")
        self.app.set_lang("en")
        self.assertEqual(self.app.state_view()["settings"]["lang"], "en")
        self.app.set_lang("zh")
        self.assertEqual(self.app.state_view()["settings"]["lang"], "zh")

    def test_lang_does_not_touch_config(self):
        with mock.patch.object(type(self.app), "apply") as spy:
            self.app.set_lang("en")
        spy.assert_not_called()


class Dictionary(unittest.TestCase):
    def setUp(self):
        self.dict = dictionary()

    def test_big_enough(self):
        # 界面文案约 110 条，缩到某个数以下说明字典被截断了
        self.assertGreaterEqual(len(self.dict), 120)

    def test_keys_are_chinese_sentences(self):
        for key in self.dict:
            self.assertTrue(key.strip(), "空的键")
            self.assertRegex(key, r"[\u4e00-\u9fff]", f"键里没有中文：{key}")

    def test_values_are_not_empty(self):
        for key, val in self.dict.items():
            self.assertTrue(str(val).strip(), f"{key} 的英文是空的")

    def test_known_copy_is_covered(self):
        # 这些是每个视图都要出的字，漏了就是英文界面里露中文
        must = ["账号", "出口", "设置", "守护", "订阅", "内核", "未启动", "外观", "语言",
                "自动", "浅色", "深色", "系泊出口", "出口纯净度", "测纯净度", "纯净度",
                "共用", "极洁净", "良好", "一般", "较差", "未测", "解除", "锁住", "复制",
                "删除", "开机自启", "托盘", "浏览器自检", "关于", "版本", "数据", "遥测",
                "源码", "隐私", "只有一个原则：能不碰就不碰。"]
        missing = [k for k in must if k not in self.dict]
        self.assertEqual(missing, [], f"字典缺这些：{missing}")

    def test_rules_look_like_pairs(self):
        text = I18N.read_text(encoding="utf-8")
        block = text[text.index("var RULES_EN = ["):text.index("];", text.index("var RULES_EN = ["))]
        self.assertGreaterEqual(block.count("new RegExp("), 20)
        self.assertNotIn('""', block)


class Wiring(unittest.TestCase):
    def test_index_loads_i18n_before_app(self):
        html = INDEX.read_text(encoding="utf-8")
        self.assertLess(html.index('src="i18n.js"'), html.index('src="app.js"'))

    def test_render_translates_last(self):
        js = APPJS.read_text(encoding="utf-8")
        body = js[js.index("function render() {"):js.index("function render() {") + 400]
        self.assertIn("translateDom", body)
        self.assertIn("LANG === 'en'", body)

    def test_settings_view_has_language_row(self):
        js = APPJS.read_text(encoding="utf-8")
        self.assertIn("langRow()", js)
        self.assertIn("data-act=\"lang\"", js)
        self.assertIn("'/api/lang'", js)

    def test_load_applies_server_language(self):
        js = APPJS.read_text(encoding="utf-8")
        self.assertIn("applyLang((S && S.settings && S.settings.lang) || 'auto')", js)


if __name__ == "__main__":
    unittest.main()
