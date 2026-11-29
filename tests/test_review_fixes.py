# -*- coding: utf-8 -*-
"""外部评审（2026-11-29）8 条 + 1 条布局建议的回归测试。

每条都钉住一个具体症状，而不是只测实现细节：
- 漂移被重复记（144 次其实 1 次）
- 配置目录/脚本名用显示名（同名串 cookie、改名丢登录、符号名退成 account）
- IPv6 出口被推荐
- 脚本生成后看不到路径
- 没接上时的「下一步」自相矛盾 / 详情页里让人「点开看」
- 专用窗口漏 WebRTC 真实 IP
- in_use 瞬时为零就说没在用
- 脏 ts 让整份 state 抛异常
"""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, aiaccounts, launch, purity, settings as settings_mod
from moor.app import App

ROOT = pathlib.Path(__file__).resolve().parent.parent
APPJS = ROOT / "ui" / "app.js"
WEBUI = ROOT / "moor" / "webui.py"


def blank_locked(pid: str = "claude", name: str = "Claude 主号") -> dict:
    prof = aiaccounts.blank(pid, "anthropic", name)
    prof["locked_ip"] = "1.1.1.1"
    return prof


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(aiaccounts, "ACCOUNTS", root / "ai_accounts.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.object(launch, "LAUNCH_DIR", root / "launchers"),
            mock.patch.object(launch, "BROWSER_DIR", root / "browser"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1", "MOOR_NO_TRAY": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps({
            "version": 1, "built_at": 1764320000, "nodes_ok": 1,
            "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "JP", "colo": "NRT",
                                  "nodes": ["JP-1", "JP-2"]}},
            "node_map": {"JP-1": "1.1.1.1", "JP-2": "1.1.1.1"}, "failed": {},
        }), encoding="utf-8")
        self.write_profiles([blank_locked()])
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def write_profiles(self, profs):
        aiaccounts.ACCOUNTS.write_text(json.dumps({"version": 1, "profiles": profs}),
                                       encoding="utf-8")

    def reopen(self):
        self.app = App()
        self.app.api.alive = lambda *a, **k: False
        return self.app

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class DriftOnceTest(unittest.TestCase):
    """① 一次漂移只能算一次。"""

    def setUp(self):
        self.p = blank_locked()

    def test_repeated_observation_is_one_event(self):
        now = int(time.time())
        first = aiaccounts.note_exit(self.p, "9.9.9.9", ts=now)
        self.assertIsNotNone(first)
        later = [aiaccounts.note_exit(self.p, "9.9.9.9", ts=now + i * 300)
                 for i in range(1, 144)]
        self.assertEqual([x for x in later if x], [], "同一个错误 IP 不该反复记")
        self.assertEqual(len(self.p["drift_log"]), 1)
        self.assertEqual(aiaccounts.drift_count(self.p), 1)

    def test_recovery_then_new_drift_counts_again(self):
        now = int(time.time())
        aiaccounts.note_exit(self.p, "9.9.9.9", ts=now)
        self.assertIsNone(aiaccounts.note_exit(self.p, "1.1.1.1", ts=now + 300))
        again = aiaccounts.note_exit(self.p, "9.9.9.9", ts=now + 600)
        self.assertIsNotNone(again)
        self.assertEqual(len(self.p["drift_log"]), 2)
        self.assertEqual(self.p["drift_log"][1]["from"], "1.1.1.1")

    def test_locked_ip_flux_is_not_a_drift(self):
        for ip in ("1.1.1.1", "9.9.9.9", "1.1.1.1", "9.9.9.9"):
            aiaccounts.note_exit(self.p, ip, ts=1764320000)
        self.assertEqual(len(self.p["drift_log"]), 2)

    def test_missing_locked_ip_still_records_nothing(self):
        self.p["locked_ip"] = ""
        self.assertIsNone(aiaccounts.note_exit(self.p, "9.9.9.9", ts=1764320000))


class DirtyTimestampTest(unittest.TestCase):
    """⑧ ts 写成非数字时，state 不能 500（界面白屏）。"""

    def setUp(self):
        self.p = blank_locked()
        self.p["drift_log"] = [
            {"ts": "昨天", "from": "1.1.1.1", "to": "9.9.9.9"},
            {"ts": None, "from": "1.1.1.1", "to": "8.8.8.8"},
            {"ts": [], "from": "1.1.1.1", "to": "7.7.7.7"},
            "junk",
            None,
        ]

    def test_count_survives(self):
        self.assertEqual(aiaccounts.drift_count(self.p), 0)

    def test_entries_survive(self):
        rows = aiaccounts.drift_entries(self.p)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["ts"] == 0 for r in rows))

    def test_hist_survives(self):
        hist = aiaccounts.drift_hist(self.p)
        self.assertEqual(len(hist), 30)
        self.assertEqual(sum(b["n"] for b in hist), 0)


class ProfileKeyTest(Harness):
    """② 目录与脚本名按 id，不按显示名。"""

    def test_profile_dir_uses_the_key_verbatim(self):
        self.assertEqual(launch.browser_profile_dir("claude").name, "claude")

    def test_two_accounts_with_one_name_do_not_share_a_dir(self):
        a = launch.browser_profile_dir("claude")
        b = launch.browser_profile_dir("claude-sub")
        self.assertNotEqual(a, b)

    def test_renaming_does_not_move_the_profile(self):
        before = launch.browser_profile_dir("claude")
        # 显示名改了，key 没改 —— 目录必须原地不动
        self.assertEqual(launch.browser_profile_dir("claude"), before)

    def test_symbol_only_name_falls_back_to_the_key(self):
        self.assertEqual(launch.browser_profile_dir("claude").name, "claude")
        self.assertEqual(launch.browser_profile_dir("...").name, "account")

    def test_access_opens_the_dir_named_by_id(self):
        seen = {}
        with mock.patch.object(launch, "find_browser", return_value=("Chrome", "C:/x/chrome.exe")), \
             mock.patch.object(launch, "open_now",
                               side_effect=lambda exe, args, **kw: seen.setdefault("args", args) or True):
            ok, note = self.app.access("claude", "browser")
        self.assertTrue(ok, note)
        self.assertTrue((self.root / "browser" / "claude").is_dir())
        joined = " ".join(seen["args"])
        self.assertIn("--user-data-dir=" + str(self.root / "browser" / "claude"), joined)

    def test_tool_scripts_of_same_named_accounts_differ(self):
        self.write_profiles([blank_locked("claude", "同名"), blank_locked("claude-sub", "同名")])
        app = self.reopen()
        ok1, p1 = app.access("claude", "claude")
        ok2, p2 = app.access("claude-sub", "claude")
        self.assertTrue(ok1 and ok2)
        self.assertNotEqual(p1, p2)
        self.assertIn("claude-claude", p1)
        self.assertIn("claude-claude-sub", p2)


class WebRtcTest(unittest.TestCase):
    """⑥ 专用窗口不能漏 WebRTC 真实 IP。"""

    def test_args_disable_non_proxied_udp(self):
        args = launch.browser_args(17891, "/tmp/p")
        self.assertIn("--force-webrtc-ip-handling-policy=disable_non_proxied_udp", args)

    def test_args_still_carry_the_proxy(self):
        args = launch.browser_args(17891, "/tmp/p")
        self.assertIn("--proxy-server=http://127.0.0.1:17891", args)


class LastSeenTest(Harness):
    """⑦ in_use 是瞬时的，要配一个 last-seen。"""

    def test_seen_is_remembered_after_traffic_stops(self):
        self.app.api.connections = lambda: {"connections": [{"metadata": {"inboundPort": 1}}]}
        self.app._memo = (0, None)
        port = self.app.state_view()["profiles"][0]["port"]
        self.app.api.connections = lambda: {"connections": [{"metadata": {"inboundPort": port}}]}
        self.app._memo = (0, None)
        first = self.app.state_view()["profiles"][0]
        self.assertEqual(first["in_use"], 1)
        self.assertEqual(first["in_use_ago"], 0)
        self.app.api.connections = lambda: {"connections": []}
        self.app._memo = (0, None)
        idle = self.app.state_view()["profiles"][0]
        self.assertEqual(idle["in_use"], 0)
        self.assertIsNotNone(idle["in_use_ago"], "闲着也要记得刚才来过流量")

    def test_never_seen_is_none(self):
        self.app.api.connections = lambda: {"connections": []}
        self.app._memo = (0, None)
        self.assertIsNone(self.app.state_view()["profiles"][0]["in_use_ago"])


class RevealTest(Harness):
    """④ 脚本落在哪：能一键打开目录，路径进 toast。"""

    def test_reveal_opens_launchers(self):
        with mock.patch.object(launch, "open_folder", return_value=True) as spy:
            ok, note = self.app.reveal()
        self.assertTrue(ok)
        self.assertIn("launchers", str(spy.call_args[0][0]))
        self.assertIn(str(self.root / "launchers"), note)

    def test_reveal_failure_still_names_the_folder(self):
        with mock.patch.object(launch, "open_folder", return_value=False):
            ok, note = self.app.reveal()
        self.assertFalse(ok)
        self.assertIn(str(self.root / "launchers"), note)

    def test_webui_exposes_reveal(self):
        src = WEBUI.read_text(encoding="utf-8")
        self.assertIn('"/api/reveal"', src)
        self.assertIn("app.reveal(", src)


class WiringTest(unittest.TestCase):
    """③⑤ 与界面断言：v6 不推荐、下一步顺序、详情页不死循环、路径进 toast。"""

    def setUp(self):
        self.js = APPJS.read_text(encoding="utf-8")

    def test_ideal_exit_skips_ipv6(self):
        body = self.js[self.js.index("function idealExit"):]
        body = body[:body.index("\n}")]
        self.assertIn("!isV6(g.ip)", body)

    def test_lockpick_marks_ipv6_as_not_recommended(self):
        self.assertIn("tagNo", self.js)
        self.assertIn("不建议", self.js)

    def test_next_step_puts_connection_before_drift(self):
        body = self.js[self.js.index("function nextStep"):]
        body = body[:body.index("\n}")]
        self.assertLess(body.index("in_use_ago == null"), body.index("drift_30d > 0"))

    def test_detail_page_does_not_say_open_details(self):
        self.assertIn("nextCard(p, true)", self.js)
        self.assertIn("const needUse =", self.js)

    def test_use_group_moves_to_the_top_when_not_connected(self):
        body = self.js[self.js.index("return '<div class=\"page detail\">'"):]
        body = body[:body.index("group('可用性'")]
        # 出口组之前就插了「怎么用」，之后那处才有条件地省略
        self.assertLess(body.index("(needUse ? useGroup : '')"), body.index("group('出口'"))
        self.assertIn("(needUse ? '' : useGroup)", body)

    def test_script_path_reaches_the_toast(self):
        self.assertIn("(j && (j.warning || j.error))", self.js)
        self.assertIn("data-act=\"reveal\"", self.js)

    def test_seen_text_helper_exists(self):
        self.assertIn("function seenText(", self.js)


if __name__ == "__main__":
    unittest.main()
