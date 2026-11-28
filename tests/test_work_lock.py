# -*- coding: utf-8 -*-
"""内核独占那把椅子，以及「量哪个端口」这件事。

两件事都属于不会报错、只会悄悄错的一类：
- 抢椅子不是原子的，两次画像就会同时跑，互相打断（55 个节点全假失败那次）；
- 端口表拿错，对账和探针量的就是别人的出口。
"""
from __future__ import annotations

import threading
import unittest
from unittest import mock

from moor import app as app_mod
from moor import configgen


def bare_app() -> app_mod.App:
    """只装被用到的那几个属性：__init__ 会碰真实数据目录。"""
    obj = object.__new__(app_mod.App)
    obj._work = False
    obj._work_lock = threading.Lock()
    obj._cfg = None
    obj.settings = {"port_base": 17891, "mixed_port": 17991,
                    "controller_port": 17992, "ui_port": 7911}
    return obj


class ClaimWorkTest(unittest.TestCase):
    def test_claim_and_release_round_trip(self):
        app = bare_app()
        self.assertTrue(app._claim_work(0.1))
        self.assertTrue(app._work)
        app._release_work()
        self.assertFalse(app._work)
        self.assertTrue(app._claim_work(0.1))
        app._release_work()

    def test_second_claim_times_out_while_held(self):
        app = bare_app()
        self.assertTrue(app._claim_work(0.1))
        self.assertFalse(app._claim_work(0.05))
        self.assertTrue(app._work)      # 没抢到不能把别人的标志清掉
        app._release_work()

    def test_claimed_stays_exclusive_under_race(self):
        app = bare_app()
        self.assertTrue(app._claim_work(0.1))
        wins = []
        lock = threading.Lock()

        def try_claim():
            got = app._claim_work(0.2)
            with lock:
                wins.append(got)

        threads = [threading.Thread(target=try_claim) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(3)
        self.assertEqual(wins, [False, False, False, False])
        app._release_work()

    def test_release_without_claim_is_survivable(self):
        app = bare_app()
        app._release_work()             # 不能抛
        self.assertFalse(app._work)
        self.assertTrue(app._claim_work(0.1))
        app._release_work()


class ListenerPortsTest(unittest.TestCase):
    def setUp(self):
        self.app = bare_app()
        self.app.sticky = mock.Mock()
        self.app.sticky.profiles.return_value = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        self.plan = {"a": 17891, "b": 17892, "c": 0}
        p = mock.patch.object(configgen, "profile_ports", return_value=self.plan)
        p.start()
        self.addCleanup(p.stop)

    def test_without_config_use_the_plan(self):
        self.assertEqual(self.app._listener_ports(), {"a": 17891, "b": 17892})

    def test_profiles_without_a_listener_are_dropped(self):
        """停用或池子被滤空的档案不生成 listener，那个端口上没有人听。"""
        self.app._cfg = {"listeners": [{"name": "ai-a", "port": 17891},
                                       {"name": "ai-b", "port": 17892}]}
        self.assertEqual(self.app._listener_ports(), {"a": 17891, "b": 17892})
        self.app._cfg = {"listeners": [{"name": "ai-b", "port": 17892}]}
        self.assertEqual(self.app._listener_ports(), {"b": 17892})

    def test_port_zero_and_broken_plan_are_ignored(self):
        self.app._cfg = {"listeners": [{"name": "ai-a", "port": 17891},
                                       {"name": "ai-c", "port": 17893}]}
        self.assertEqual(self.app._listener_ports(), {"a": 17891})
        with mock.patch.object(configgen, "profile_ports", side_effect=RuntimeError("坏了")):
            self.assertEqual(self.app._listener_ports(), {})


if __name__ == "__main__":
    unittest.main()
