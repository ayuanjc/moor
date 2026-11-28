# -*- coding: utf-8 -*-
"""两处评审问题的回归：
1. 档案端口固定 —— 停用 / 池子为空 / 删除别的档案，都不能让端口错一格；
   界面显示的端口必须等于配置里 listener 的端口。
2. 界面服务挡跨站写请求（CSRF），但 curl / 脚本照常能用。
全部零网络：HTTP 测试只起在 127.0.0.1 的随机端口上。
"""
from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from moor import aiaccounts, ai_exitmap, configgen, purity, settings as settings_mod, webui
from moor.app import App

ST = {"mixed_port": 17991, "controller_port": 17992, "ui_port": 7911, "secret": "",
      "main_group": "出口", "port_base": 17891}

SUB = {"proxies": [
    {"name": "SG-1", "type": "trojan", "server": "a.example", "port": 443, "password": "p"},
    {"name": "US-1", "type": "trojan", "server": "c.example", "port": 443, "password": "p"},
]}

EXITMAP = {
    "version": 1, "built_at": 1764320000, "nodes_total": 2, "nodes_ok": 2,
    "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1"]},
              "2.2.2.2": {"ip": "2.2.2.2", "loc": "US", "nodes": ["US-1"]}},
    "node_map": {"SG-1": "1.1.1.1", "US-1": "2.2.2.2"},
    "failed": {},
}


def prof(pid, service="anthropic", locked="", enabled=True, port=None):
    p = {"id": pid, "name": pid, "service": service, "enabled": enabled,
         "locked_ip": locked, "bind_group": "AI-" + pid, "bind_node": ""}
    if port is not None:
        p["port"] = port
    return p


def listener_ports(cfg):
    return {x["name"][3:]: x["port"] for x in cfg["listeners"]}


class PortPlan(unittest.TestCase):
    def test_disabled_profile_keeps_its_slot(self):
        """以前：a 停用 → b 的 listener 变成 17891，界面却显示 17892。"""
        ps = [prof("a", enabled=False), prof("b", "openai", "2.2.2.2")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertEqual(listener_ports(cfg), {"b": 17892})

    def test_empty_pool_profile_keeps_its_slot(self):
        ps = [prof("a", locked="9.9.9.9"), prof("b", "openai", "2.2.2.2")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertEqual(listener_ports(cfg), {"b": 17892})

    def test_stored_port_wins(self):
        ps = [prof("a", locked="1.1.1.1", port=18000), prof("b", "openai", "2.2.2.2")]
        cfg = configgen.build(SUB, ST, profiles=ps, exitmap=EXITMAP)
        self.assertEqual(listener_ports(cfg), {"a": 18000, "b": 17891})

    def test_reserved_ports_skipped(self):
        st = dict(ST, port_base=17991)            # 撞上混合端口和控制端口
        plan = configgen.profile_ports([prof("a"), prof("b")], st)
        self.assertEqual(plan, {"a": 17993, "b": 17994})

    def test_duplicate_stored_port_reassigned(self):
        plan = aiaccounts.port_plan([prof("a", port=17891), prof("b", port=17891)], 17891)
        self.assertEqual(plan, {"a": 17891, "b": 17892})

    def test_bad_stored_port_ignored(self):
        plan = aiaccounts.port_plan([prof("a", port=True), prof("b", port=80)], 17891)
        self.assertEqual(plan, {"a": 17891, "b": 17892})

    def test_out_of_range_gives_zero(self):
        plan = aiaccounts.port_plan([prof("a"), prof("b")], 65535)
        self.assertEqual(plan, {"a": 65535, "b": 0})


class AppPorts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", root / "accounts.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.object(configgen, "CONFIG", root / "config.yaml"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps(EXITMAP), encoding="utf-8")
        db = {"version": 1, "profiles": [prof("a", locked="1.1.1.1"),
                                         prof("b", "openai", "2.2.2.2")]}
        aiaccounts.ACCOUNTS.write_text(json.dumps(db), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False
        self.app._sub = dict(SUB)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def shown(self):
        self.app._memo = (0.0, None)
        return {p["id"]: p["port"] for p in self.app.state_view()["profiles"]}

    def test_ports_persisted_on_start(self):
        saved = json.loads(aiaccounts.ACCOUNTS.read_text(encoding="utf-8"))
        self.assertEqual({p["id"]: p.get("port") for p in saved["profiles"]},
                         {"a": 17891, "b": 17892})

    def test_ui_port_equals_listener_port(self):
        self.app.sticky.db["profiles"][0]["enabled"] = False
        cfg = self.app._build()
        self.assertEqual(listener_ports(cfg), {"b": 17892})
        self.assertEqual(self.shown()["b"], 17892)

    def test_delete_does_not_shift_others(self):
        ok, why = self.app.delete_profile("a")
        self.assertTrue(ok, why)
        self.assertEqual(self.shown(), {"b": 17892})
        self.assertEqual(listener_ports(configgen.read()), {"b": 17892})


class _FakeApp:
    def __init__(self):
        self.quits = 0
        self.theme = "auto"

    def state_view(self):
        return {"version": "test", "theme": self.theme}

    def request_quit(self):
        self.quits += 1

    def set_theme(self, theme):
        self.theme = theme
        return True, ""


class CrossSite(unittest.TestCase):
    def setUp(self):
        self.app = _FakeApp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), webui._make_handler(self.app))
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def post(self, path, body=b"", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": "127.0.0.1:%d" % self.port}
        h.update(headers or {})
        conn.request("POST", path, body=body, headers=h)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data

    def test_curl_without_origin_still_works(self):
        """文档里的退路：curl -X POST /api/quit，不带 Origin、不带请求体。"""
        status, _ = self.post("/api/quit")
        self.assertEqual(status, 200)
        self.assertEqual(self.app.quits, 1)

    def test_own_page_allowed(self):
        status, _ = self.post("/api/theme", b'{"theme":"dark"}', {
            "Content-Type": "application/json",
            "Origin": "http://127.0.0.1:%d" % self.port, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200)
        self.assertEqual(self.app.theme, "dark")

    def test_localhost_origin_allowed(self):
        status, _ = self.post("/api/theme", b'{"theme":"light"}', {
            "Origin": "http://localhost:%d" % self.port})
        self.assertEqual(status, 200)

    def test_foreign_origin_refused(self):
        """恶意网页的 text/plain 简单请求：不预检，但浏览器一定带 Origin。"""
        status, _ = self.post("/api/quit", b'{}', {
            "Content-Type": "text/plain", "Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(self.app.quits, 0)

    def test_cross_site_fetch_metadata_refused(self):
        status, _ = self.post("/api/theme", b'{"theme":"dark"}', {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assertEqual(self.app.theme, "auto")

    def test_same_site_other_port_refused(self):
        """同机别的端口上的页面（另一个本地服务被攻破）也不行。"""
        status, _ = self.post("/api/quit", b"", {"Origin": "http://127.0.0.1:1"})
        self.assertEqual(status, 403)
        status, _ = self.post("/api/quit", b"", {"Sec-Fetch-Site": "same-site"})
        self.assertEqual(status, 403)
        self.assertEqual(self.app.quits, 0)

    def test_null_origin_refused(self):
        status, _ = self.post("/api/quit", b"", {"Origin": "null"})
        self.assertEqual(status, 403)

    def test_i18n_is_served(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/i18n.js", headers={"Host": "127.0.0.1:%d" % self.port})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        # 漏在白名单外时英文界面整个不生效（预览服务器不走白名单，所以以前没暴露）
        self.assertEqual(resp.status, 200)


if __name__ == "__main__":
    unittest.main()
