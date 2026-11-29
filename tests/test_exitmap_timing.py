"""画像的计时与失败归因：慢要能说出慢在哪，坏要能分清怎么坏的。

零网络：requests.Session 换成假对象，或者探针直接注入；不起内核、不连订阅。
"""
from __future__ import annotations

import json
import time
import unittest
from unittest import mock

import requests

from moor import ai_exitmap, sticky


class FakeApi:
    def __init__(self, fail: tuple = ()):
        self.selected: list = []
        self.fail = set(fail)

    def select(self, group: str, name: str) -> None:
        if name in self.fail:
            raise RuntimeError("switch broke")
        self.selected.append((group, name))


class OkSession:
    """requests.Session 的替身：HTTP 200 + 一段真 trace 文本。"""

    calls: list = []
    status = 200
    text = "ip=1.1.1.1\nloc=SG\ncolo=SIN\n"

    def __init__(self, *a, **kw):
        self.trust_env = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, timeout=None, proxies=None):
        OkSession.calls.append(url)
        r = mock.Mock()
        r.status_code = OkSession.status
        r.text = OkSession.text
        return r


class BoomSession(OkSession):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.exc = OkSession.error

    def get(self, url, timeout=None, proxies=None):
        OkSession.calls.append(url)
        raise OkSession.error


class TraceDiagTest(unittest.TestCase):
    def setUp(self) -> None:
        OkSession.calls = []
        OkSession.status = 200
        OkSession.text = "ip=1.1.1.1\nloc=SG\ncolo=SIN\n"

    def test_ok_fills_attempts_kind_source(self) -> None:
        diag: dict = {}
        with mock.patch.object(ai_exitmap.requests, "Session", OkSession):
            out = ai_exitmap.trace_exit(1, service="anthropic", diag=diag)
        self.assertIsNotNone(out)
        self.assertEqual(out["ip"], "1.1.1.1")
        self.assertEqual(diag["attempts"], 1)
        self.assertEqual(diag["kind"], "ok")
        self.assertEqual(diag["source"], ai_exitmap.TRACE_URLS[0])
        self.assertGreaterEqual(diag["ms"], 0)

    def test_service_pins_the_endpoint(self) -> None:
        with mock.patch.object(ai_exitmap.requests, "Session", OkSession):
            ai_exitmap.trace_exit(1, service="openai")
        self.assertEqual(OkSession.calls, [ai_exitmap.SERVICE_TRACE["openai"]])

    def test_timeout_is_the_expensive_kind(self) -> None:
        OkSession.error = requests.Timeout("read timeout")
        BoomSession.error = OkSession.error
        diag: dict = {}
        with mock.patch.object(ai_exitmap.requests, "Session", BoomSession):
            out = ai_exitmap.trace_exit(1, diag=diag)
        self.assertIsNone(out)
        self.assertEqual(diag["attempts"], len(ai_exitmap.TRACE_URLS))
        self.assertEqual(diag["kind"], "timeout")

    def test_http_status_becomes_a_named_kind(self) -> None:
        OkSession.status = 403
        diag: dict = {}
        with mock.patch.object(ai_exitmap.requests, "Session", OkSession):
            out = ai_exitmap.trace_exit(1, diag=diag)
        self.assertIsNone(out)
        self.assertEqual(diag["kind"], "http-403")

    def test_empty_trace_text_is_not_ok(self) -> None:
        OkSession.text = "<html>blocked</html>"
        diag: dict = {}
        with mock.patch.object(ai_exitmap.requests, "Session", OkSession):
            self.assertIsNone(ai_exitmap.trace_exit(1, diag=diag))
        self.assertEqual(diag["kind"], "empty")

    def test_kind_of_mapping(self) -> None:
        self.assertEqual(ai_exitmap._kind_of(None), "empty")
        self.assertEqual(ai_exitmap._kind_of(requests.Timeout()), "timeout")
        self.assertEqual(ai_exitmap._kind_of(requests.ConnectionError()), "conn")
        self.assertEqual(ai_exitmap._kind_of(requests.exceptions.SSLError()), "tls")
        self.assertEqual(ai_exitmap._kind_of(ValueError("x")), "error")


class BuildTimingTest(unittest.TestCase):
    def test_injected_probe_records_stages(self) -> None:
        api = FakeApi()
        out = ai_exitmap.build(["a", "b", "c"], api, 1, group="G",
                               probe=lambda: {"ip": "1.1.1.1", "loc": "sg"},
                               settle=0.0)
        t = out["timing"]
        self.assertEqual(out["nodes_ok"], 3)
        self.assertEqual(t["settle_ms"], 0)
        self.assertEqual(t["requests"], 0)          # 假探针不报 attempts
        self.assertEqual(len(t["slowest"]), 3)
        self.assertEqual(t["fail_kinds"], {})
        self.assertGreaterEqual(t["avg_node_ms"], 0)
        self.assertEqual(t["total_ms"], out["duration_ms"])
        json.dumps(out)                            # 要能直接存盘

    def test_probe_failure_kind_is_counted_per_node(self) -> None:
        api = FakeApi()
        seen: list = []

        def fake_probe(port, timeout=6.0, service="", diag=None):
            if diag is not None:
                diag.update(attempts=3, kind="timeout", ms=18000)
            seen.append(port)
            return None

        with mock.patch.object(ai_exitmap, "trace_exit", fake_probe):
            out = ai_exitmap.build(["a", "b"], api, 17991, group="G", settle=0.0)
        self.assertEqual(out["nodes_ok"], 0)
        self.assertEqual(out["failed"], {"a": "出口不可测", "b": "出口不可测"})
        self.assertEqual(out["timing"]["fail_kinds"], {"timeout": 2})
        self.assertEqual(out["timing"]["requests"], 6)   # 2 节点 × 3 个端点
        self.assertEqual(seen, [17991, 17991])

    def test_switch_failure_is_reported_and_cheap(self) -> None:
        api = FakeApi(fail=("b",))
        out = ai_exitmap.build(["a", "b"], api, 1, group="G",
                               probe=lambda: {"ip": "1.1.1.1"}, settle=0.0)
        self.assertIn("b", out["failed"])
        self.assertIn("切换失败", out["failed"]["b"])
        self.assertEqual(out["timing"]["probe_ms"], 0)

    def test_budget_break_marks_the_rest(self) -> None:
        api = FakeApi()

        def slow() -> dict:
            time.sleep(0.6)
            return {"ip": "1.1.1.1"}

        out = ai_exitmap.build(["a", "b", "c", "d", "e"], api, 1, group="G",
                               probe=slow, settle=0.0, budget_s=1)
        self.assertEqual(out["nodes_ok"], 2)
        rest = [n for n, why in out["failed"].items() if why == "超预算未测"]
        self.assertEqual(rest, ["c", "d", "e"])
        self.assertIn("timing", out)


class _EchoApi(FakeApi):
    """select 之后 current 立刻说「已经是它了」：理想内核的行为。"""

    def __init__(self):
        super().__init__()
        self.polls = 0

    def current(self, group: str) -> str:
        self.polls += 1
        return self.selected[-1][1] if self.selected else ""


class _LagApi(FakeApi):
    """前 lag 次问还是旧值，之后才切过去：验证真的是在轮询而不是只问一次。"""

    def __init__(self, lag: int = 3):
        super().__init__()
        self.lag = lag
        self.polls = 0

    def current(self, group: str) -> str:
        self.polls += 1
        if self.polls <= self.lag:
            return "old"
        return self.selected[-1][1] if self.selected else ""


class _StubbornApi(FakeApi):
    """怎么问都还是旧值：只能等满 settle，然后照常探测。"""

    def current(self, group: str) -> str:
        return "old"


class _BrokenApi(FakeApi):
    """current 自己会抛：当确认不了，退回盲等，绝不让画像挂掉。"""

    def current(self, group: str) -> str:
        raise RuntimeError("api busy")


class ConfirmSwitchTest(unittest.TestCase):
    def _build(self, api, nodes=("a", "b", "c"), settle=0.5):
        t0 = time.time()
        out = ai_exitmap.build(list(nodes), api, 1, group="G",
                               probe=lambda: {"ip": "1.1.1.1"}, settle=settle)
        return out, time.time() - t0

    def test_confirmed_switch_skips_the_blind_wait(self) -> None:
        api = _EchoApi()
        out, wall = self._build(api, settle=0.5)
        self.assertEqual(out["nodes_ok"], 3)
        self.assertGreater(api.polls, 0)               # 真的问了
        # 只证明「比盲等便宜」：settle=0.5 → 500ms 预算，确认到了就提前返回。
        # 不钉具体毫秒 —— 共享 runner 上 sleep 粒度不可控（实测到过 441ms）。
        self.assertLess(out["timing"]["settle_ms"], 500)
        self.assertLess(wall, 1.0)                     # 3 个节点还在 500ms 量级内

    def test_polls_until_the_group_reports_the_new_node(self) -> None:
        api = _LagApi(lag=3)
        out, _ = self._build(api, nodes=("a",), settle=0.5)
        self.assertEqual(out["nodes_ok"], 1)
        self.assertGreaterEqual(api.polls, 4)          # 3 次旧值 + 至少 1 次新值
        # 3 次轮询的睡眠一共 70ms，但 runner 上实测到过 441ms（慢机器上 sleep 会拖）；
        # 唯一稳的判据是「没等满 500ms 预算就回来了」，别钉死毫秒数
        self.assertLess(out["timing"]["settle_ms"], 500)

    def test_unconfirmed_switch_waits_the_whole_budget(self) -> None:
        out, _ = self._build(_StubbornApi(), nodes=("a",), settle=0.2)
        self.assertEqual(out["nodes_ok"], 1)           # 等满了照样探
        self.assertGreaterEqual(out["timing"]["settle_ms"], 180)

    def test_api_without_current_falls_back_to_sleep(self) -> None:
        out, _ = self._build(FakeApi(), nodes=("a",), settle=0.2)
        self.assertEqual(out["nodes_ok"], 1)
        self.assertGreaterEqual(out["timing"]["settle_ms"], 180)

    def test_current_raising_is_not_fatal(self) -> None:
        out, _ = self._build(_BrokenApi(), nodes=("a",), settle=0.2)
        self.assertEqual(out["nodes_ok"], 1)
        self.assertEqual(out["failed"], {})
        self.assertGreaterEqual(out["timing"]["settle_ms"], 180)

    def test_zero_settle_is_still_a_no_op(self) -> None:
        api = _EchoApi()
        out, _ = self._build(api, nodes=("a",), settle=0.0)
        self.assertEqual(out["timing"]["settle_ms"], 0)
        self.assertEqual(api.polls, 0)


class BuildBudgetTest(unittest.TestCase):
    def test_floor_matches_the_old_constant(self) -> None:
        self.assertEqual(sticky.build_budget(0), sticky.BUILD_BUDGET_S)
        self.assertEqual(sticky.build_budget(10), sticky.BUILD_BUDGET_S)
        self.assertEqual(sticky.build_budget(-5), sticky.BUILD_BUDGET_S)

    def test_scales_with_node_count(self) -> None:
        self.assertEqual(sticky.build_budget(100), 400)
        self.assertEqual(sticky.build_budget(101), 404)

    def test_capped_for_giant_subscriptions(self) -> None:
        self.assertEqual(sticky.build_budget(450), sticky.BUILD_BUDGET_MAX_S)
        self.assertEqual(sticky.build_budget(100000), sticky.BUILD_BUDGET_MAX_S)
        self.assertEqual(sticky.BUILD_BUDGET_MAX_S, 1800)


if __name__ == "__main__":
    unittest.main()
