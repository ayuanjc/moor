# -*- coding: utf-8 -*-
"""配置生成：组、端口、规则、以及「不能出现悬空引用」这一条硬约束。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from moor import configgen

ST = {"mixed_port": 7891, "controller_port": 9091, "secret": "s3cret",
      "main_group": "出口", "port_base": 17891}

SUB = {"proxies": [
    {"name": "SG-1", "type": "trojan", "server": "a.example", "port": 443, "password": "p"},
    {"name": "SG-2", "type": "trojan", "server": "b.example", "port": 443, "password": "p"},
    {"name": "US-1", "type": "trojan", "server": "c.example", "port": 443, "password": "p"},
]}

EXITMAP = {
    "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1", "SG-2"]},
              "2.2.2.2": {"ip": "2.2.2.2", "loc": "US", "nodes": ["US-1"]}},
    "node_map": {"SG-1": "1.1.1.1", "SG-2": "1.1.1.1", "US-1": "2.2.2.2"},
}


def prof(pid="claude", service="anthropic", locked="", enabled=True, bind_node=""):
    return {"id": pid, "name": pid, "service": service, "enabled": enabled,
            "locked_ip": locked, "bind_group": "AI-" + pid, "bind_node": bind_node}


def group_of(cfg, name):
    for g in cfg["proxy-groups"]:
        if g["name"] == name:
            return g
    return None


class Build(unittest.TestCase):
    def test_no_profile_only_main_group(self):
        cfg = configgen.build(SUB, ST, profiles=[], exitmap={})
        names = [g["name"] for g in cfg["proxy-groups"]]
        self.assertEqual(names, ["出口"])
        self.assertEqual(cfg["rules"], ["MATCH,出口"])

    def test_main_group_has_all_nodes_and_direct(self):
        cfg = configgen.build(SUB, ST, profiles=[], exitmap={})
        self.assertEqual(group_of(cfg, "出口")["proxies"], ["SG-1", "SG-2", "US-1", "DIRECT"])

    def test_unlocked_profile_gets_all_nodes(self):
        cfg = configgen.build(SUB, ST, profiles=[prof()], exitmap={})
        self.assertEqual(sorted(group_of(cfg, "AI-claude")["proxies"]), ["SG-1", "SG-2", "US-1"])

    def test_locked_profile_only_pool(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        self.assertEqual(group_of(cfg, "AI-claude")["proxies"], ["SG-1", "SG-2"])

    def test_bound_node_goes_first(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1", bind_node="SG-2")], exitmap=EXITMAP)
        self.assertEqual(group_of(cfg, "AI-claude")["proxies"], ["SG-2", "SG-1"])

    def test_empty_pool_builds_nothing(self):
        """池子空的时候宁可不建组：建了空组等于让它指向不存在的节点。"""
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="9.9.9.9")], exitmap=EXITMAP)
        self.assertIsNone(group_of(cfg, "AI-claude"))
        self.assertEqual(cfg["listeners"], [])
        self.assertEqual(cfg["rules"], ["MATCH,出口"])

    def test_listener_shape(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        self.assertEqual(cfg["listeners"], [{
            "name": "ai-claude", "type": "mixed", "port": 17891,
            "listen": "127.0.0.1", "proxy": "AI-claude"}])

    def test_second_profile_port_increments(self):
        ps = [prof("a", "anthropic", "1.1.1.1"), prof("b", "openai", "2.2.2.2")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertEqual([x["port"] for x in cfg["listeners"]], [17891, 17892])

    def test_domain_rules_for_single_profile_service(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        self.assertIn("DOMAIN-SUFFIX,claude.ai,AI-claude", cfg["rules"])
        self.assertIn("DOMAIN-SUFFIX,anthropic.com,AI-claude", cfg["rules"])
        self.assertEqual(cfg["rules"][-1], "MATCH,出口")

    def test_two_profiles_same_service_no_domain_rules(self):
        """同一个域名只能指一个组，否则 A 账号的流量会被送到 B 的出口。"""
        ps = [prof("a", "anthropic", "1.1.1.1"), prof("b", "anthropic", "2.2.2.2")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertFalse([r for r in cfg["rules"] if "claude.ai" in r])

    def test_disabled_profile_ignored(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(enabled=False)], exitmap={})
        self.assertIsNone(group_of(cfg, "AI-claude"))

    def test_node_name_with_comma_is_cleaned(self):
        sub = {"proxies": [{"name": "香港,01", "type": "ss", "server": "x", "port": 1}]}
        cfg = configgen.build(sub, ST, profiles=[], exitmap={})
        self.assertEqual(cfg["proxies"][0]["name"], "香港 01")

    def test_duplicate_node_names_get_suffix(self):
        sub = {"proxies": [{"name": "X", "type": "ss", "server": "a", "port": 1},
                           {"name": "X", "type": "ss", "server": "b", "port": 1}]}
        cfg = configgen.build(sub, ST, profiles=[], exitmap={})
        self.assertEqual([p["name"] for p in cfg["proxies"]], ["X", "X #2"])

    def test_secret_and_ports_from_settings(self):
        cfg = configgen.build(SUB, ST, profiles=[], exitmap={})
        self.assertEqual(cfg["mixed-port"], 7891)
        self.assertEqual(cfg["external-controller"], "127.0.0.1:9091")
        self.assertEqual(cfg["secret"], "s3cret")


class Sanitize(unittest.TestCase):
    def test_rule_policy_shapes(self):
        self.assertEqual(configgen._rule_policy("DOMAIN-SUFFIX,a.com,G1"), "G1")
        self.assertEqual(configgen._rule_policy("IP-CIDR,1.1.1.1/32,G2,no-resolve"), "G2")
        self.assertEqual(configgen._rule_policy("RULE-SET,cn,Direct"), "Direct")
        self.assertEqual(configgen._rule_policy("MATCH,出口"), "出口")
        self.assertEqual(configgen._rule_policy("AND,((DOMAIN,a.com),(NETWORK,udp)),G3"), "G3")

    def test_rewire_only_touches_policy(self):
        out = configgen._rewire("DOMAIN-SUFFIX,GPT.com,GONE", "GONE", "出口")
        self.assertEqual(out, "DOMAIN-SUFFIX,GPT.com,出口")

    def test_sanitize_fixes_dangling_rule(self):
        cfg = {"proxies": [{"name": "a"}], "proxy-groups": [{"name": "出口", "type": "select", "proxies": ["a"]}],
               "rules": ["DOMAIN-SUFFIX,x.com,不存在", "MATCH,出口"]}
        out = configgen._sanitize(cfg, "出口")
        self.assertEqual(out["rules"][0], "DOMAIN-SUFFIX,x.com,出口")

    def test_sanitize_fixes_dangling_listener(self):
        cfg = {"proxies": [], "proxy-groups": [{"name": "出口", "type": "select", "proxies": []}],
               "listeners": [{"name": "l", "type": "mixed", "port": 1, "proxy": "不存在"}],
               "rules": ["MATCH,出口"]}
        out = configgen._sanitize(cfg, "出口")
        self.assertEqual(out["listeners"][0]["proxy"], "出口")

    def test_built_config_has_no_dangling_reference(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        known = {p["name"] for p in cfg["proxies"]} | {g["name"] for g in cfg["proxy-groups"]}
        known |= configgen.SPECIAL_POLICIES
        for rule in cfg["rules"]:
            self.assertIn(configgen._rule_policy(rule), known)
        for item in cfg["listeners"]:
            self.assertIn(item["proxy"], known)


class RoundTrip(unittest.TestCase):
    def test_write_and_read(self):
        cfg = configgen.build(SUB, ST, profiles=[prof(locked="1.1.1.1")], exitmap=EXITMAP)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.yaml"
            configgen.write(cfg, target)
            self.assertTrue(target.is_file())
            back = yaml.safe_load(target.read_text(encoding="utf-8"))
            self.assertEqual(back["proxy-groups"][0]["name"], "出口")
            self.assertEqual([x["port"] for x in back["listeners"]], [17891])
            self.assertEqual(configgen.read(target)["secret"], "s3cret")
            self.assertFalse(list(Path(tmp).glob(".config-*")))


if __name__ == "__main__":
    unittest.main()
