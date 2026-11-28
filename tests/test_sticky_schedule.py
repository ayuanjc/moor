# -*- coding: utf-8 -*-
"""巡检节奏：探针 BAD 之后必须几秒级复查，全好才回到正常间隔。

这两件事都属于「坏了没人发现」的类型：节奏算错不会报错，只会让用户在最需要
热切的时候干等十分钟。所以把调度单独钉住。
"""
from __future__ import annotations

import unittest
from unittest import mock

from moor import ai_exitmap, aiaccounts, aiprobe, settings as settings_mod
from moor import sticky as sticky_mod

BAD_RESULT = {"service": "anthropic", "state": "unreachable", "ts": 1}
OK_RESULT = {"service": "anthropic", "state": "ok", "ts": 1}


class FakeApi:
    """调度测试不该碰内核：谁调内核谁失败。"""

    def delay(self, *a, **k):
        raise AssertionError("调度测试不该探节点")

    def select(self, *a, **k):
        raise AssertionError("调度测试不该切节点")


def accounts():
    return {"version": 1, "profiles": [
        {"id": "claude", "name": "Claude", "service": "anthropic", "enabled": True,
         "locked_ip": "", "bind_group": "AI-claude", "bind_node": "", "last_probe": {}},
    ]}


class RetrySchedule(unittest.TestCase):
    def setUp(self):
        self.patches = [
            mock.patch.object(aiaccounts, "load", side_effect=accounts),
            mock.patch.object(aiaccounts, "save"),
            mock.patch.object(aiaccounts, "note_exit", return_value=None),
            mock.patch.object(ai_exitmap, "trace_exit",
                              return_value={"ip": "1.1.1.1", "loc": "SG"}),
            # 档案的出口按它自己的端口量；给个端口让巡检走「量到了」那条路
            mock.patch.object(ai_exitmap, "trace_neutral",
                              return_value={"ip": "1.1.1.1"}),
            # 档案的出口按它自己的端口量；这里给一个端口，让巡检走「量到了」那条路
            mock.patch.object(ai_exitmap, "trace_neutral",
                              return_value={"ip": "1.1.1.1"}),
            mock.patch.object(ai_exitmap, "is_v6", return_value=False),
            mock.patch.object(ai_exitmap, "load", return_value=None),
            mock.patch.object(aiprobe, "remember"),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def make(self, probe_result, interval=600, retry=30, cached=None):
        settings = {"probe_interval": interval, "retry_interval": retry,
                    "sticky": True, "drift_alert": True}
        st = sticky_mod.Sticky(settings, FakeApi(), port=17991,
                               ports=lambda: {"claude": 17891})
        self.probe = mock.patch.object(aiprobe, "probe", return_value=dict(probe_result)).start()
        self.cached = mock.patch.object(aiprobe, "cached", return_value=cached).start()
        self.addCleanup(mock.patch.stopall)
        return st

    def test_bad_schedules_fast_retry(self):
        st = self.make(BAD_RESULT)
        out = st.tick()
        self.assertEqual(out["bad"], ["claude"])
        self.assertEqual(out["next_check_s"], 30)
        self.assertTrue(0 < st.next_check_in() <= 30)

    def test_healthy_uses_full_interval(self):
        st = self.make(OK_RESULT)
        out = st.tick()
        self.assertEqual(out["bad"], [])
        self.assertEqual(out["next_check_s"], 600)
        self.assertTrue(590 < st.next_check_in() <= 600)

    def test_backoff_doubles_while_still_bad(self):
        st = self.make(BAD_RESULT)
        waits = [st.tick(force=True)["next_check_s"] for _ in range(4)]
        self.assertEqual(waits, [30, 60, 120, 240])

    def test_backoff_never_exceeds_interval(self):
        st = self.make(BAD_RESULT, interval=120)
        waits = [st.tick(force=True)["next_check_s"] for _ in range(6)]
        self.assertEqual(waits, [30, 60, 120, 120, 120, 120])

    def test_recheck_bypasses_probe_cache(self):
        st = self.make(BAD_RESULT)
        st.tick()
        self.assertEqual(self.cached.call_count, 1)   # 首轮先看缓存
        st.tick(force=True)
        self.assertEqual(self.cached.call_count, 1)   # 复查轮不再看缓存
        self.assertEqual(self.probe.call_count, 2)    # 而是真的又探了一次

    def test_skips_before_due(self):
        st = self.make(OK_RESULT)
        st.tick()
        self.assertEqual(st.tick(), {"skipped": True})

    def test_recovery_resets_rhythm(self):
        st = self.make(BAD_RESULT)
        st.tick()
        self.probe.return_value = dict(OK_RESULT)
        out = st.tick(force=True)
        self.assertEqual(out["next_check_s"], 600)
        self.assertEqual(st.state()["bad_streak"], 0)

    def test_retry_interval_is_clamped(self):
        for raw, want in ((1, 15), (30, 30), (9999, 300), ("bad", 30)):
            settings = {"probe_interval": 600, "retry_interval": raw}
            st = sticky_mod.Sticky(settings, FakeApi(), port=17991,
                               ports=lambda: {"claude": 17891})
            self.assertEqual(st.retry_interval(), want, raw)

    def test_defaults_are_registered(self):
        self.assertEqual(settings_mod.DEFAULTS["retry_interval"], 30)
        self.assertLess(settings_mod.DEFAULTS["retry_interval"],
                        settings_mod.DEFAULTS["probe_interval"])


if __name__ == "__main__":
    unittest.main()
