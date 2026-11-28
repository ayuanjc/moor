"""订阅多路兜底：主订阅不通就按顺序顶上，失败不毁掉手上还能用的配置。

全程零网络：只要 fetch 层被替换成假函数就够了。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import app as app_mod
from moor import settings as settings_mod
from moor import subscription


def _sub(n: int = 3) -> dict:
    return {
        "proxies": [{"name": "n" + str(i), "type": "ss", "server": "1.1.1.1", "port": 80}
                    for i in range(n)],
        "_ua": "clash.meta",
    }


class CleanUrlsTest(unittest.TestCase):
    def test_strip_drop_empty_and_dedupe(self) -> None:
        self.assertEqual(
            subscription.clean_urls(["  https://a/sub ", "", "https://a/sub", "https://b/sub"]),
            ["https://a/sub", "https://b/sub"],
        )

    def test_none_and_scalar(self) -> None:
        self.assertEqual(subscription.clean_urls(None), [])
        self.assertEqual(subscription.clean_urls([]), [])

    def test_safe_host_hides_token(self) -> None:
        self.assertEqual(subscription.safe_host("https://tok3n@example.com:8443/api?a=b"),
                         "example.com")
        self.assertEqual(subscription.safe_host("不是地址"), "")
        self.assertEqual(subscription.safe_host(""), "")


class TrySourcesTest(unittest.TestCase):
    def test_first_source_wins_and_stops(self) -> None:
        calls: list = []

        def fake(url, ua="", timeout=25):
            calls.append(url)
            return _sub(4)

        sub, used, errors = subscription.try_sources(
            ["https://a", "https://b"], fetch_one=fake)
        self.assertEqual(used, "https://a")
        self.assertEqual(errors, [])
        self.assertEqual(len(sub["proxies"]), 4)
        self.assertEqual(calls, ["https://a"], "第一条就成功，不该再打备用")

    def test_falls_back_to_second(self) -> None:
        calls: list = []

        def fake(url, ua="", timeout=25):
            calls.append(url)
            if url == "https://a":
                raise subscription.SubscriptionError("HTTP 403")
            return _sub(2)

        sub, used, errors = subscription.try_sources(
            ["https://a", "https://b"], fetch_one=fake)
        self.assertEqual(used, "https://b")
        self.assertEqual(len(errors), 1)
        self.assertIn("HTTP 403", errors[0][1])
        self.assertEqual(len(sub["proxies"]), 2)
        self.assertEqual(calls, ["https://a", "https://b"])

    def test_generic_error_is_wrapped_not_raised(self) -> None:
        def fake(url, ua="", timeout=25):
            if url == "https://a":
                raise OSError("网线被猫咬断了")
            return _sub(1)

        _sub2, used, errors = subscription.try_sources(
            ["https://a", "https://b"], fetch_one=fake)
        self.assertEqual(used, "https://b")
        self.assertIn("下载失败", errors[0][1])

    def test_all_fail_message_names_every_source(self) -> None:
        def fake(url, ua="", timeout=25):
            raise subscription.SubscriptionError("订阅里没有可用节点（机场可能限流）")

        with self.assertRaises(subscription.SubscriptionError) as cm:
            subscription.try_sources(["https://a", "https://b"], fetch_one=fake)
        msg = str(cm.exception)
        self.assertIn("主订阅", msg)
        self.assertIn("备用 1", msg)
        self.assertIn("没有可用节点", msg)

    def test_single_source_language(self) -> None:
        def fake(url, ua="", timeout=25):
            raise subscription.SubscriptionError("订阅是空的（0 字节）")

        with self.assertRaises(subscription.SubscriptionError) as cm:
            subscription.try_sources(["https://a"], fetch_one=fake)
        msg = str(cm.exception)
        self.assertIn("订阅不可用", msg)
        self.assertNotIn("备用", msg)

    def test_empty_addresses(self) -> None:
        with self.assertRaises(subscription.SubscriptionError):
            subscription.try_sources([], fetch_one=lambda u, **k: _sub())


class SettingsListTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="moor-settings-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.object(settings_mod, "ensure_dirs")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = Path(self.tmp) / "settings.json"

    def _load(self, raw: dict):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False)
        return settings_mod.Settings(self.path)

    def test_newline_text_becomes_list(self) -> None:
        s = self._load({"sub_fallbacks": "https://a\n https://b \nhttps://a\n\n"})
        self.assertEqual(s["sub_fallbacks"], ["https://a", "https://b"])
        self.assertIn("sub_fallbacks", s.fixed)

    def test_bad_type_falls_back_to_empty(self) -> None:
        s = self._load({"sub_fallbacks": 5})
        self.assertEqual(s["sub_fallbacks"], [])
        self.assertIn("sub_fallbacks", s.fixed)

    def test_non_string_items_dropped(self) -> None:
        s = self._load({"sub_fallbacks": ["https://a", 3, None, "  "]})
        self.assertEqual(s["sub_fallbacks"], ["https://a"])

    def test_clean_list_untouched(self) -> None:
        s = self._load({"sub_fallbacks": ["https://a", "https://b"]})
        self.assertEqual(s["sub_fallbacks"], ["https://a", "https://b"])
        self.assertNotIn("sub_fallbacks", s.fixed)

    def test_set_accepts_list(self) -> None:
        s = self._load({})
        bad = s.set(sub_fallbacks=["https://a", "https://a", "https://b"])
        self.assertEqual(bad, [])
        self.assertEqual(s["sub_fallbacks"], ["https://a", "https://b"])


class ImportSubTest(unittest.TestCase):
    """app.import_sub 的接线：主地址进 settings，实际生效的进 sub_used。"""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="moor-import-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.object(settings_mod, "ensure_dirs")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = settings_mod.Settings(Path(self.tmp) / "settings.json")
        self.notes: list = []
        self.applied: list = []
        obj = object.__new__(app_mod.App)   # 不走 __init__：内核、订阅都不用真起
        obj.settings = self.settings
        obj._sub = {}
        obj._notify = lambda title, msg="": self.notes.append((title, msg))
        obj.apply = lambda why="": (self.applied.append(why), (True, ""))[1]
        self.obj = obj

    def test_primary_ok(self) -> None:
        with mock.patch.object(subscription, "import_url", side_effect=lambda u, ua="", timeout=25: _sub(5)):
            ok, note = self.obj.import_sub(" https://main ", "", [])
        self.assertTrue(ok, note)
        self.assertEqual(self.settings["sub_url"], "https://main")
        self.assertEqual(self.settings["sub_used"], "https://main")
        self.assertEqual(self.settings["sub_fallbacks"], [])
        self.assertEqual(len(self.obj._sub["proxies"]), 5)
        self.assertEqual(self.applied, ["订阅"])
        self.assertEqual(self.notes, [("订阅已导入", "5 个节点")])

    def test_fallback_used_and_primary_kept(self) -> None:
        def fake(url, ua="", timeout=25):
            if url == "https://main":
                raise subscription.SubscriptionError("订阅里没有可用节点（机场可能限流）")
            return _sub(7)

        with mock.patch.object(subscription, "import_url", side_effect=fake):
            ok, note = self.obj.import_sub("https://main", "", ["https://backup"])
        self.assertTrue(ok, note)
        self.assertEqual(self.settings["sub_url"], "https://main", "主地址不能被悄悄换掉")
        self.assertEqual(self.settings["sub_used"], "https://backup")
        self.assertEqual(self.settings["sub_fallbacks"], ["https://backup"])
        self.assertEqual(len(self.obj._sub["proxies"]), 7)
        self.assertEqual(self.notes[0][0], "主订阅不通，已换备用")

    def test_all_fail_keeps_previous_sub(self) -> None:
        self.obj._sub = _sub(1)

        def fake(url, ua="", timeout=25):
            raise subscription.SubscriptionError("HTTP 403")

        with mock.patch.object(subscription, "import_url", side_effect=fake):
            ok, note = self.obj.import_sub("https://main", "", ["https://backup"])
        self.assertFalse(ok)
        self.assertIn("主订阅", note)
        self.assertIn("备用 1", note)
        self.assertEqual(len(self.obj._sub["proxies"]), 1, "失败不能把手上能用的配置冲掉")
        self.assertEqual(self.settings["sub_url"], "", "失败也不写 settings")
        self.assertEqual(self.applied, [])

    def test_none_keeps_existing_fallbacks(self) -> None:
        self.settings.set(sub_fallbacks=["https://old-backup"])
        with mock.patch.object(subscription, "import_url", side_effect=lambda u, ua="", timeout=25: _sub(2)):
            ok, _note = self.obj.import_sub("https://main", "")
        self.assertTrue(ok)
        self.assertEqual(self.settings["sub_fallbacks"], ["https://old-backup"],
                         "老前端不带 fallbacks 字段时不能把备用列表清空")

    def test_empty_url(self) -> None:
        ok, note = self.obj.import_sub("   ", "", [])
        self.assertFalse(ok)
        self.assertIn("空的", note)


if __name__ == "__main__":
    unittest.main()
