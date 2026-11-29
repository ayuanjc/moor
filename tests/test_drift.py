# -*- coding: utf-8 -*-
"""漂移历史：清单要能说清「哪几次」，曲线要能说清「哪天多」。

后端算完再交给界面 —— 分桶依赖本地日历，绝不能让 1464 行的界面自己推导，
否则跨午夜、跨时区、跨夏令时三种情况各错一次。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, purity, settings as settings_mod
from moor.app import App

EXITMAP = {
    "version": 1, "built_at": 1764320000, "duration_ms": 1000, "group": "出口",
    "nodes_total": 2, "nodes_ok": 2,
    "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1"]}},
    "node_map": {"SG-1": "1.1.1.1"},
    "failed": {},
}

# 用真实当下：drift_count 与 drift_hist 都按「现在」取窗口，
# 写死一个固定时间戳会在一年后全部落到窗口外（曾经真的这么错过一次）
NOW = int(time.time())


def _midnight(ts: int) -> int:
    t = time.localtime(ts)
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))


def _profile(*entries) -> dict:
    return {"id": "claude", "locked_ip": "1.1.1.1", "drift_log": list(entries)}


class KindTest(unittest.TestCase):
    def test_unlock_by_prefix(self):
        self.assertEqual(aiaccounts._drift_kind({"from": "1.1.1.1", "why": "解锁 用户操作"}), "unlock")

    def test_service_lock_cleared_by_prefix(self):
        self.assertEqual(aiaccounts._drift_kind({"from": "2.2.2.2", "why": "解除分锁 openai：用户操作"}), "svc")

    def test_empty_to_is_unlock(self):
        self.assertEqual(aiaccounts._drift_kind({"from": "1.1.1.1", "to": "", "why": ""}), "unlock")

    def test_real_drift(self):
        self.assertEqual(aiaccounts._drift_kind({"from": "1.1.1.1", "to": "2.2.2.2"}), "drift")


class EntriesTest(unittest.TestCase):
    def test_newest_first(self):
        p = _profile({"ts": 100, "from": "1.1.1.1", "to": "2.2.2.2"},
                     {"ts": 200, "from": "2.2.2.2", "to": "3.3.3.3"},
                     {"ts": 300, "from": "3.3.3.3", "to": "4.4.4.4"})
        rows = aiaccounts.drift_entries(p)
        self.assertEqual([r["ts"] for r in rows], [300, 200, 100])

    def test_limit_keeps_the_latest(self):
        p = _profile(*[{"ts": i, "from": "a", "to": "b"} for i in range(1, 11)])
        rows = aiaccounts.drift_entries(p, limit=3)
        self.assertEqual([r["ts"] for r in rows], [10, 9, 8])

    def test_fields_are_normalized(self):
        p = _profile({"ts": "1764320000", "from": None, "to": "2.2.2.2", "node": None})
        row = aiaccounts.drift_entries(p)[0]
        self.assertEqual(row["ts"], 1764320000)
        self.assertEqual(row["from"], "")
        self.assertEqual(row["node"], "")
        self.assertEqual(row["kind"], "drift")

    def test_bad_entries_are_skipped_not_fatal(self):
        p = _profile("garbage", None, {"ts": 1, "from": "a", "to": "b"})
        rows = aiaccounts.drift_entries(p)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ts"], 1)

    def test_empty(self):
        self.assertEqual(aiaccounts.drift_entries({}), [])


class HistTest(unittest.TestCase):
    def test_thirty_buckets_ending_today(self):
        hist = aiaccounts.drift_hist(_profile(), 30, now=NOW)
        self.assertEqual(len(hist), 30)
        today = time.strftime("%m-%d", time.localtime(NOW))
        self.assertEqual(hist[-1]["label"], today)
        self.assertEqual(hist[-1]["date"], time.strftime("%Y-%m-%d", time.localtime(NOW)))
        self.assertTrue(all(b["n"] == 0 for b in hist))

    def test_counts_land_on_the_right_day(self):
        mid = _midnight(NOW)
        p = _profile({"ts": mid + 3600, "from": "a", "to": "b"},
                     {"ts": mid + 7200, "from": "a", "to": "c"},
                     {"ts": mid - 86400 + 60, "from": "a", "to": "d"})
        hist = aiaccounts.drift_hist(p, 30, now=NOW)
        self.assertEqual(hist[-1]["n"], 2)
        self.assertEqual(hist[-2]["n"], 1)
        self.assertEqual(sum(b["n"] for b in hist), 3)

    def test_unlock_is_not_a_drift(self):
        mid = _midnight(NOW)
        p = _profile({"ts": mid + 60, "from": "1.1.1.1", "to": "", "why": "解锁 用户操作"},
                     {"ts": mid + 120, "from": "2.2.2.2", "to": "", "why": "解除分锁 openai：用户操作"})
        hist = aiaccounts.drift_hist(p, 30, now=NOW)
        self.assertEqual(sum(b["n"] for b in hist), 0)

    def test_entries_outside_the_window_are_ignored(self):
        mid = _midnight(NOW)
        p = _profile({"ts": mid - 40 * 86400, "from": "a", "to": "b"})
        hist = aiaccounts.drift_hist(p, 30, now=NOW)
        self.assertEqual(sum(b["n"] for b in hist), 0)

    def test_days_is_clamped(self):
        self.assertEqual(len(aiaccounts.drift_hist({}, 0, now=NOW)), 1)
        self.assertEqual(len(aiaccounts.drift_hist({}, 500, now=NOW)), 90)

    def test_total_matches_buckets(self):
        mid = _midnight(NOW)
        p = _profile({"ts": mid + 10, "from": "a", "to": "b"},
                     {"ts": mid - 86400 + 10, "from": "a", "to": "c"})
        hist = aiaccounts.drift_hist(p, 30, now=NOW)
        self.assertEqual(aiaccounts.drift_total(p, 30, now=NOW), sum(b["n"] for b in hist))
        self.assertEqual(aiaccounts.drift_total(p, 30, now=NOW), 2)


class StateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        mid = _midnight(NOW)
        self.accounts = {"version": 1, "profiles": [
            {"id": "claude", "name": "Claude", "service": "anthropic", "enabled": True,
             "locked_ip": "1.1.1.1", "bind_group": "AI-claude", "bind_node": "SG-1",
             "last_probe": {"anthropic": {"state": "ok"}},
             "drift_log": [{"ts": mid + 60, "from": "1.1.1.1", "to": "9.9.9.9", "node": "SG-2"}]},
        ]}
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", root / "accounts.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps(EXITMAP), encoding="utf-8")
        aiaccounts.ACCOUNTS.write_text(json.dumps(self.accounts), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_profile_carries_hist_and_log(self):
        prof = [p for p in self.app.state_view()["profiles"] if p["id"] == "claude"][0]
        self.assertEqual(len(prof["drift_hist"]), 30)
        self.assertEqual(prof["drift_log"][0]["to"], "9.9.9.9")
        self.assertEqual(prof["drift_log"][0]["node"], "SG-2")
        self.assertEqual(prof["drift_30d"], 1)

    def test_state_survives_a_dirty_log(self):
        # 档案是在 App() 里读进内存的：改文件之后必须重开 App，否则断言的是旧对象
        self.accounts["profiles"][0]["drift_log"] = [None, "x", {"ts": 0},
                                                     {"ts": 1, "from": "a", "to": "b"}]
        aiaccounts.ACCOUNTS.write_text(json.dumps(self.accounts), encoding="utf-8")
        app = App()
        app.api.alive = lambda *a, **k: False
        prof = [p for p in app.state_view()["profiles"] if p["id"] == "claude"][0]
        self.assertEqual(prof["drift_log"][0]["ts"], 1)
        self.assertEqual(prof["drift_log"][0]["kind"], "drift")


class WiringTest(unittest.TestCase):
    """界面是字符串拼接，没有类型检查：只能查符号在不在，防止改名后静默失效。"""

    def setUp(self):
        self.root = Path(__file__).resolve().parent.parent

    def test_ui_has_spark_and_group(self):
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function spark(hist)", js)
        self.assertIn("function driftGroup(p)", js)
        self.assertIn("driftGroup(p) +", js)
        self.assertIn("p.drift_hist", js)
        self.assertIn("p.drift_log", js)

    def test_css_has_spark(self):
        css = (self.root / "ui" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".spark{", css)
        self.assertIn(".sparkBar.on{", css)

    def test_dictionary_has_the_words(self):
        i18n = (self.root / "ui" / "i18n.js").read_text(encoding="utf-8")
        for word in ("漂移记录", "一次都没有", "解除分锁", "最近一次"):
            self.assertIn('"' + word + '":', i18n)


if __name__ == "__main__":
    unittest.main()
