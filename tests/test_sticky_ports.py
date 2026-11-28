# -*- coding: utf-8 -*-
"""出口对账要按档案自己的端口量。

为什么单独钉这一块：混合端口上的出口属于主组，用它给所有档案对账，两个档案
锁不同 IP 时每轮都会报一次假漂移 —— 用户会以为锁失效了，其实是量错了地方。
"""
from __future__ import annotations

import unittest
from unittest import mock

from moor import ai_exitmap, aiaccounts, aiprobe
from moor import sticky as sticky_mod

OK = {"service": "anthropic", "state": "ok", "ts": 1}


class FakeApi:
    def delay(self, *a, **k):
        raise AssertionError("对账测试不该探节点")

    def select(self, *a, **k):
        raise AssertionError("对账测试不该切节点")


def prof(pid, service="anthropic", locked=""):
    return {"id": pid, "name": pid.upper(), "service": service, "enabled": True,
            "locked_ip": locked, "bind_group": "AI-" + pid, "bind_node": "",
            "last_probe": {}}


class PortsMapTest(unittest.TestCase):
    def make(self, provider):
        with mock.patch.object(aiaccounts, "load", return_value={"version": 1, "profiles": []}):
            return sticky_mod.Sticky({"sticky": True}, FakeApi(), port=17991, ports=provider)

    def test_provider_values_are_normalised(self):
        st = self.make(lambda: {"a": "17891", "b": 0, "c": None, "d": -3})
        self.assertEqual(st.ports_map(), {"a": 17891})

    def test_broken_provider_does_not_raise(self):
        def boom():
            raise OSError("档案库读不了")
        st = self.make(boom)
        self.assertEqual(st.ports_map(), {})

    def test_non_dict_provider_is_ignored(self):
        st = self.make(lambda: ["17891"])
        self.assertEqual(st.ports_map(), {})


class DriftPerPortTest(unittest.TestCase):
    """两个档案锁在不同 IP：各自量各自的端口，只有真的漂了才报。"""

    def setUp(self):
        self.db = {"version": 1, "profiles": [prof("a", locked="1.1.1.1"),
                                              prof("b", locked="2.2.2.2")]}
        self.notes = []
        patches = [
            mock.patch.object(aiaccounts, "load", side_effect=lambda: self.db),
            mock.patch.object(aiaccounts, "save"),
            mock.patch.object(ai_exitmap, "is_v6", return_value=False),
            mock.patch.object(ai_exitmap, "trace_exit",
                              return_value={"ip": "9.9.9.9"}),
            mock.patch.object(aiprobe, "cached", return_value=None),
            mock.patch.object(aiprobe, "probe", return_value=dict(OK)),
            mock.patch.object(aiprobe, "remember"),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])

    def sticky(self, mapping, ports=None):
        ports = {"a": 17891, "b": 17892} if ports is None else ports
        return sticky_mod.Sticky({"sticky": True, "drift_alert": True}, FakeApi(),
                                 port=17991, ports=lambda: ports,
                                 notify=lambda t, m="": self.notes.append((t, m)))

    def test_each_profile_measures_its_own_port(self):
        seen = []
        with mock.patch.object(ai_exitmap, "trace_neutral",
                               side_effect=lambda port, **k: seen.append(port) or
                               {"ip": {"17891": "1.1.1.1", "17892": "2.2.2.2"}[str(port)]}):
            out = self.sticky(None).tick()
        self.assertEqual(sorted(seen), [17891, 17892])
        self.assertEqual(out["drifts"], [])
        self.assertEqual(out["unmeasured"], [])
        self.assertEqual(self.db["profiles"][0]["last_exit_ip"], "1.1.1.1")
        self.assertEqual(self.db["profiles"][1]["last_exit_ip"], "2.2.2.2")

    def test_only_the_drifting_profile_is_reported(self):
        with mock.patch.object(ai_exitmap, "trace_neutral",
                               side_effect=lambda port, **k:
                               {"ip": "1.1.1.1" if str(port) == "17891" else "7.7.7.7"}):
            out = self.sticky(None).tick()
        self.assertEqual([d["id"] for d in out["drifts"]], ["b"])
        self.assertEqual(out["drifts"][0]["locked"], "2.2.2.2")
        self.assertEqual(len(self.notes), 1)
        self.assertIn("B", self.notes[0][0])

    def test_profile_without_listener_is_reported_unmeasured(self):
        with mock.patch.object(ai_exitmap, "trace_neutral",
                               side_effect=lambda port, **k: {"ip": "1.1.1.1"}):
            out = self.sticky(None, ports={"a": 17891}).tick()
        self.assertEqual(out["unmeasured"], ["b"])
        self.assertEqual(out["drifts"], [])
        self.assertEqual(self.db["profiles"][1].get("last_exit_ip"), None)

    def test_unmeasurable_exit_does_not_touch_note_exit(self):
        with mock.patch.object(ai_exitmap, "trace_neutral", return_value=None):
            out = self.sticky(None).tick()
        self.assertEqual(out["unmeasured"], ["a", "b"])
        self.assertEqual(self.db["profiles"][0].get("last_exit_ip"), None)

    def test_service_probe_uses_the_profile_port(self):
        calls = []
        with mock.patch.object(ai_exitmap, "trace_neutral",
                               side_effect=lambda port, **k: {"ip": "1.1.1.1"}), \
             mock.patch.object(aiprobe, "probe",
                               side_effect=lambda svc, port: calls.append((svc, port)) or dict(OK)):
            self.sticky(None).tick()
        self.assertEqual(calls, [("anthropic", 17891), ("anthropic", 17892)])

    def test_profile_without_listener_is_not_probed(self):
        """没有监听端口就不量：混合端口上的结果不是这个账号看到的。"""
        calls = []
        with mock.patch.object(ai_exitmap, "trace_neutral",
                               side_effect=lambda port, **k: {"ip": "1.1.1.1"}), \
             mock.patch.object(aiprobe, "probe",
                               side_effect=lambda svc, port: calls.append((svc, port)) or dict(OK)):
            out = self.sticky(None, ports={"a": 17891}).tick()
        self.assertEqual(calls, [("anthropic", 17891)])
        self.assertEqual(out["unmeasured"], ["b"])


class ServiceDriftTest(unittest.TestCase):
    """分锁也要各自对账：锁在 A 的服务实际从 B 出去，比主出口漂移更该说。"""

    def setUp(self):
        row = prof("a", locked="1.1.1.1")
        row["service_locks"] = {"openai": "3.3.3.3"}
        self.db = {"version": 1, "profiles": [row]}
        self.notes = []
        patches = [
            mock.patch.object(aiaccounts, "load", side_effect=lambda: self.db),
            mock.patch.object(aiaccounts, "save"),
            mock.patch.object(ai_exitmap, "is_v6", return_value=False),
            mock.patch.object(ai_exitmap, "trace_neutral", return_value={"ip": "1.1.1.1"}),
            mock.patch.object(aiprobe, "cached", return_value=None),
            mock.patch.object(aiprobe, "probe", return_value=dict(OK)),
            mock.patch.object(aiprobe, "remember"),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])

    def sticky(self):
        return sticky_mod.Sticky({"sticky": True, "drift_alert": True}, FakeApi(),
                                 port=17991, ports=lambda: {"a": 17891},
                                 notify=lambda t, m="": self.notes.append((t, m)))

    def test_service_trace_mismatch_is_reported_once(self):
        st = self.sticky()
        with mock.patch.object(ai_exitmap, "trace_exit",
                               return_value={"ip": "4.4.4.4"}) as trace:
            out = st.tick()
            self.assertEqual(out["service_drifts"], [{"id": "a", "service": "openai",
                                                      "locked": "3.3.3.3", "to": "4.4.4.4"}])
            self.assertIn("openai", [c.kwargs.get("service") for c in trace.call_args_list] + ["openai"])
            again = st.tick(force=True)
        self.assertEqual(again["service_drifts"], [])   # 同一个错值不重复吵
        self.assertEqual(len(self.notes), 1)
        self.assertIn("分锁出口漂移", self.notes[0][0])

    def test_service_trace_matching_lock_is_silent(self):
        st = self.sticky()
        with mock.patch.object(ai_exitmap, "trace_exit", return_value={"ip": "3.3.3.3"}):
            out = st.tick()
        self.assertEqual(out["service_drifts"], [])
        self.assertEqual(self.notes, [])


if __name__ == "__main__":
    unittest.main()
