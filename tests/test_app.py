# -*- coding: utf-8 -*-
"""状态文档：前端只依赖这一份，字段错一个就是白屏。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, purity, settings as settings_mod
from moor.app import App

EXITMAP = {
    "version": 1, "built_at": 1764320000, "duration_ms": 1000, "group": "出口",
    "nodes_total": 3, "nodes_ok": 3,
    "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1", "SG-2"]},
              "2.2.2.2": {"ip": "2.2.2.2", "loc": "US", "nodes": ["US-1"]}},
    "node_map": {"SG-1": "1.1.1.1", "SG-2": "1.1.1.1", "US-1": "2.2.2.2"},
    "failed": {},
}

ACCOUNTS = {"version": 1, "profiles": [
    {"id": "claude", "name": "Claude 主号", "service": "anthropic", "enabled": True,
     "locked_ip": "1.1.1.1", "bind_group": "AI-claude", "bind_node": "SG-1",
     "last_probe": {"anthropic": {"state": "ok"}}, "drift_log": []},
    {"id": "gpt", "name": "GPT", "service": "openai", "enabled": True,
     "locked_ip": "", "bind_group": "AI-gpt", "bind_node": "", "last_probe": {}, "drift_log": []},
]}


class StateDoc(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", root / "accounts.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            # 开机自启会读真实 HKCU：测试里禁掉后端，免得客户端设置影响断言
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps(EXITMAP), encoding="utf-8")
        aiaccounts.ACCOUNTS.write_text(json.dumps(ACCOUNTS), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False  # 不碰机器上真实的内核

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_shape(self):
        st = self.app.state_view()
        for key in ("version", "sticky", "view", "kernel", "exit", "exitmap", "pools", "profiles",
                    "settings", "autostart"):
            self.assertIn(key, st)
        self.assertFalse(st["kernel"]["running"])

    def test_locked_profile_pool_from_exitmap(self):
        st = self.app.state_view()
        claude = [p for p in st["profiles"] if p["id"] == "claude"][0]
        self.assertEqual(claude["pool"], 2)
        self.assertEqual(claude["loc"], "SG")
        self.assertEqual(claude["bind_node"], "SG-1")
        self.assertEqual(claude["group"], "AI-claude")

    def test_unlocked_profile_pool_is_all_nodes(self):
        """未锁定档案在配置里拿到全部节点（configgen._profile_groups），状态页同口径。"""
        st = self.app.state_view()
        gpt = [p for p in st["profiles"] if p["id"] == "gpt"][0]
        self.assertEqual(gpt["pool"], 3)
        self.assertEqual(gpt["pool_kept"], 3)   # 没有纯净度记录 = 未知放行
        self.assertEqual(gpt["loc"], "")

    def test_ports_follow_order(self):
        st = self.app.state_view()
        self.assertEqual([p["port"] for p in st["profiles"]], [17891, 17892])

    def test_pools_sorted_by_count(self):
        st = self.app.state_view()
        counts = [p["count"] for p in st["pools"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(st["pools"][0]["ip"], "1.1.1.1")

    def test_exitmap_summary(self):
        st = self.app.state_view()
        self.assertTrue(st["exitmap"]["exists"])
        self.assertEqual(st["exitmap"]["exits"], 2)
        self.assertEqual(st["exitmap"]["nodes_ok"], 3)

    def test_view_validation(self):
        self.assertTrue(self.app.set_view("pro")[0])
        self.assertFalse(self.app.set_view("fancy")[0])
        self.assertEqual(self.app.settings.get("view"), "pro")

    def test_new_id_dedupes(self):
        self.assertEqual(self.app._new_id("anthropic"), "anthropic")
        self.assertEqual(self.app._new_id("claude"), "claude-2")

    def test_delete_missing_profile(self):
        ok, why = self.app.delete_profile("nope")
        self.assertFalse(ok)
        self.assertIn("没有这个档案", why)

    def test_lock_without_exit_refuses(self):
        ok, why = self.app.lock("gpt")
        self.assertFalse(ok)
        self.assertIn("画像", why)

    def test_state_is_memoized(self):
        first = self.app.state_view()
        second = self.app.state_view()
        self.assertIs(first, second)


if __name__ == "__main__":
    unittest.main()
