# -*- coding: utf-8 -*-
"""按服务分锁：同一个本地端口，按域名把不同服务送到不同出口。

三层都要测：档案层的锁语义（谁能改、谁不能）、配置生成（组/端口/规则形状）、
以及状态文档（界面只认这一份）。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, configgen, purity, subscription
from moor import settings as settings_mod
from moor.app import App

ST = {"mixed_port": 7891, "controller_port": 9091, "secret": "s3cret",
      "main_group": "出口", "port_base": 17891}

SUB = {"proxies": [
    {"name": "SG-1", "type": "trojan", "server": "a.example", "port": 443, "password": "p"},
    {"name": "SG-2", "type": "trojan", "server": "b.example", "port": 443, "password": "p"},
    {"name": "US-1", "type": "trojan", "server": "c.example", "port": 443, "password": "p"},
    {"name": "JP-1", "type": "trojan", "server": "d.example", "port": 443, "password": "p"},
]}

EXITMAP = {
    "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1", "SG-2"]},
              "2.2.2.2": {"ip": "2.2.2.2", "loc": "US", "nodes": ["US-1"]},
              "3.3.3.3": {"ip": "3.3.3.3", "loc": "JP", "nodes": ["JP-1"]}},
    "node_map": {"SG-1": "1.1.1.1", "SG-2": "1.1.1.1", "US-1": "2.2.2.2", "JP-1": "3.3.3.3"},
}


def prof(pid="claude", service="anthropic", locked="", enabled=True,
         bind_node="", locks=None):
    p = {"id": pid, "name": pid, "service": service, "enabled": enabled,
         "locked_ip": locked, "bind_group": "AI-" + pid, "bind_node": bind_node}
    if locks is not None:
        p["service_locks"] = locks
    return p


def group_of(cfg, name):
    for g in cfg["proxy-groups"]:
        if g["name"] == name:
            return g
    return None


def rule_policies(cfg):
    return [configgen._rule_policy(r) for r in cfg["rules"]]


class ArchiveLock(unittest.TestCase):
    """档案层：分锁只能被显式设置/解除，主锁与它互不影响。"""

    def test_blank_has_empty_locks(self):
        self.assertEqual(aiaccounts.blank("a")["service_locks"], {})

    def test_validate_ok(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = {"openai": "1.1.1.1", "anthropic": ""}
        ok, why = aiaccounts.validate(p)
        self.assertTrue(ok, why)

    def test_validate_rejects_unknown_service(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = {"nope": "1.1.1.1"}
        ok, why = aiaccounts.validate(p)
        self.assertFalse(ok)
        self.assertIn("nope", why)

    def test_validate_rejects_bad_ip(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = {"openai": "not-an-ip"}
        ok, why = aiaccounts.validate(p)
        self.assertFalse(ok)
        self.assertIn("service_locks", why)

    def test_validate_rejects_non_dict(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = ["openai"]
        ok, why = aiaccounts.validate(p)
        self.assertFalse(ok)

    def test_locks_filter_empty_values(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = {"openai": "1.1.1.1", "xai": "", "anthropic": None}
        self.assertEqual(aiaccounts.service_locks(p), {"openai": "1.1.1.1"})

    def test_locks_tolerate_garbage(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = "oops"
        self.assertEqual(aiaccounts.service_locks(p), {})
        self.assertEqual(aiaccounts.service_lock(p, "openai"), "")

    def test_set_requires_known_service(self):
        p = aiaccounts.blank("a")
        ok, why = aiaccounts.set_service_lock(p, "nope", "1.1.1.1")
        self.assertFalse(ok)
        self.assertIn("service", why)

    def test_set_requires_ip(self):
        p = aiaccounts.blank("a")
        ok, why = aiaccounts.set_service_lock(p, "openai", "x")
        self.assertFalse(ok)
        self.assertIn("出口 IP", why)

    def test_set_falls_back_to_last_exit(self):
        p = aiaccounts.blank("a")
        p["last_exit_ip"] = "2.2.2.2"
        ok, why = aiaccounts.set_service_lock(p, "openai", "")
        self.assertTrue(ok, why)
        self.assertEqual(aiaccounts.service_lock(p, "openai"), "2.2.2.2")

    def test_set_refuses_to_switch(self):
        p = aiaccounts.blank("a")
        aiaccounts.set_service_lock(p, "openai", "1.1.1.1")
        ok, why = aiaccounts.set_service_lock(p, "openai", "2.2.2.2")
        self.assertFalse(ok)
        self.assertIn("1.1.1.1", why)
        self.assertEqual(aiaccounts.service_lock(p, "openai"), "1.1.1.1")

    def test_set_same_ip_is_idempotent(self):
        p = aiaccounts.blank("a")
        aiaccounts.set_service_lock(p, "openai", "1.1.1.1")
        ok, why = aiaccounts.set_service_lock(p, "openai", "1.1.1.1")
        self.assertTrue(ok, why)

    def test_set_repairs_bad_container(self):
        p = aiaccounts.blank("a")
        p["service_locks"] = "oops"
        ok, why = aiaccounts.set_service_lock(p, "openai", "1.1.1.1")
        self.assertTrue(ok, why)
        self.assertEqual(p["service_locks"], {"openai": "1.1.1.1"})

    def test_clear_when_absent(self):
        p = aiaccounts.blank("a")
        ok, why = aiaccounts.clear_service_lock(p, "openai")
        self.assertFalse(ok)
        self.assertIn("没有单独锁定", why)

    def test_clear_removes_only_that_service(self):
        p = aiaccounts.blank("a")
        p["locked_ip"] = "1.1.1.1"
        aiaccounts.set_service_lock(p, "openai", "2.2.2.2")
        aiaccounts.set_service_lock(p, "xai", "3.3.3.3")
        ok, why = aiaccounts.clear_service_lock(p, "openai", "测试")
        self.assertTrue(ok, why)
        self.assertEqual(aiaccounts.service_locks(p), {"xai": "3.3.3.3"})
        self.assertEqual(p["locked_ip"], "1.1.1.1")   # 主锁一个字都没动
        self.assertTrue(p["drift_log"][-1]["why"].startswith("解除分锁 openai"))

    def test_clear_empties_container(self):
        p = aiaccounts.blank("a")
        aiaccounts.set_service_lock(p, "openai", "2.2.2.2")
        aiaccounts.clear_service_lock(p, "openai")
        self.assertEqual(p["service_locks"], {})


class Grouping(unittest.TestCase):
    """配置生成：多一个组、多一条端口内的规则，端口两处必须一致。"""

    def test_service_lock_makes_extra_group(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        names = [g["name"] for g in cfg["proxy-groups"]]
        self.assertIn("AI-claude-openai", names)
        self.assertEqual(group_of(cfg, "AI-claude-openai")["proxies"], ["US-1"])
        self.assertEqual(group_of(cfg, "AI-claude")["proxies"], ["SG-1", "SG-2"])

    def test_unlocked_profile_can_still_split(self):
        p = prof(locked="", locks={"openai": "3.3.3.3"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        self.assertEqual(group_of(cfg, "AI-claude")["proxies"], ["SG-1", "SG-2", "US-1", "JP-1"])
        self.assertEqual(group_of(cfg, "AI-claude-openai")["proxies"], ["JP-1"])

    def test_same_ip_as_main_makes_no_group(self):
        p = prof(locked="1.1.1.1", locks={"openai": "1.1.1.1"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        names = [g["name"] for g in cfg["proxy-groups"]]
        self.assertNotIn("AI-claude-openai", names)

    def test_listener_drops_proxy_when_split(self):
        """有分锁时 listener 不能写 proxy：它会把整个端口钉死在一个组上。"""
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        self.assertEqual(cfg["listeners"], [{
            "name": "ai-claude", "type": "mixed", "port": 17891, "listen": "127.0.0.1"}])

    def test_listener_keeps_proxy_without_split(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        self.assertEqual(cfg["listeners"][0]["proxy"], "AI-claude")

    def test_instp_rules_point_to_service_group(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        self.assertIn("AND,((IN-PORT,17891),(DOMAIN-SUFFIX,chatgpt.com)),AI-claude-openai",
                      cfg["rules"])
        self.assertIn("AND,((IN-PORT,17891),(DOMAIN-SUFFIX,openai.com)),AI-claude-openai",
                      cfg["rules"])

    def test_instp_fallback_covers_rest_of_port(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        self.assertIn("IN-PORT,17891,AI-claude", cfg["rules"])

    def test_port_rules_come_before_global_rules(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        rules = cfg["rules"]
        last_port = max(i for i, r in enumerate(rules) if "IN-PORT" in r)
        first_global = min(i for i, r in enumerate(rules) if r.startswith("DOMAIN-SUFFIX"))
        self.assertLess(last_port, first_global)
        self.assertEqual(rules[-1], "MATCH,出口")

    def test_global_rule_skipped_for_scoped_service_only(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        self.assertNotIn("DOMAIN-SUFFIX,chatgpt.com,AI-claude", cfg["rules"])
        self.assertIn("DOMAIN-SUFFIX,claude.ai,AI-claude", cfg["rules"])

    def test_unknown_service_ip_keeps_proxy(self):
        """分锁的 IP 在画像里没有节点 → 不建组、listener 回到老样子，不能半个配置。"""
        p = prof(locked="1.1.1.1", locks={"openai": "9.9.9.9"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        names = [g["name"] for g in cfg["proxy-groups"]]
        self.assertNotIn("AI-claude-openai", names)
        self.assertEqual(cfg["listeners"][0]["proxy"], "AI-claude")
        self.assertFalse([r for r in cfg["rules"] if "chatgpt.com" in r])

    def test_no_dangling_reference_with_split(self):
        p = prof(locked="1.1.1.1", locks={"openai": "2.2.2.2"})
        cfg = configgen.build(SUB, ST, profiles=[p], exitmap=EXITMAP)
        known = {x["name"] for x in cfg["proxies"]} | {g["name"] for g in cfg["proxy-groups"]}
        known |= configgen.SPECIAL_POLICIES
        for rule in cfg["rules"]:
            self.assertIn(configgen._rule_policy(rule), known)
        for item in cfg["listeners"]:
            self.assertIn(str(item.get("proxy") or "AI-claude"), known)

    def test_ports_stay_sequential_with_split(self):
        ps = [prof("a", "anthropic", "1.1.1.1", locks={"openai": "2.2.2.2"}),
              prof("b", "xai", "3.3.3.3")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertEqual([x["port"] for x in cfg["listeners"]], [17891, 17892])
        self.assertIn("AND,((IN-PORT,17891),(DOMAIN-SUFFIX,openai.com)),AI-a-openai", cfg["rules"])
        self.assertIn("DOMAIN-SUFFIX,x.ai,AI-b", cfg["rules"])


class AppLevel(unittest.TestCase):
    """应用层：分锁落盘、主锁不动、状态文档里有这两块字段。"""

    ACCOUNTS = {"version": 1, "profiles": [
        {"id": "claude", "name": "Claude 主号", "service": "anthropic", "enabled": True,
         "locked_ip": "1.1.1.1", "bind_group": "AI-claude", "bind_node": "SG-1",
         "last_probe": {}, "drift_log": []},
    ]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", root / "ai_accounts.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.object(subscription, "load_cache", lambda: dict(SUB)),
            mock.patch.object(configgen, "write", lambda cfg, path=None: "config.yaml"),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps(EXITMAP), encoding="utf-8")
        aiaccounts.ACCOUNTS.write_text(json.dumps(self.ACCOUNTS), encoding="utf-8")
        self.app = App()
        self.app.kernel.running = lambda: False
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _saved(self):
        db = json.loads(aiaccounts.ACCOUNTS.read_text(encoding="utf-8"))
        return db["profiles"][0]

    def test_lock_service_keeps_main_lock(self):
        ok, note = self.app.lock("claude", ip="2.2.2.2", service="openai")
        self.assertTrue(ok, note)
        p = self._saved()
        self.assertEqual(p["service_locks"], {"openai": "2.2.2.2"})
        self.assertEqual(p["locked_ip"], "1.1.1.1")

    def test_lock_service_rejects_unknown_service(self):
        ok, why = self.app.lock("claude", ip="2.2.2.2", service="nope")
        self.assertFalse(ok)
        # 拒绝时不落盘：文件里连字段都还是原来的样子
        self.assertEqual(aiaccounts.service_locks(self._saved()), {})

    def test_unlock_service_clears_only_that(self):
        self.app.lock("claude", ip="2.2.2.2", service="openai")
        ok, note = self.app.unlock("claude", service="openai")
        self.assertTrue(ok, note)
        p = self._saved()
        self.assertEqual(p["service_locks"], {})
        self.assertEqual(p["locked_ip"], "1.1.1.1")

    def test_state_exposes_service_locks_and_pools(self):
        self.app.lock("claude", ip="2.2.2.2", service="openai")
        st = self.app.state_view()
        claude = [x for x in st["profiles"] if x["id"] == "claude"][0]
        self.assertEqual(claude["service_locks"], {"openai": "2.2.2.2"})
        self.assertEqual(claude["service_pools"], {"openai": 1})
        self.assertIn("anthropic", st["services"])
        self.assertEqual(sorted(claude["service_locks"]), ["openai"])


if __name__ == "__main__":
    unittest.main()
