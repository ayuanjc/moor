# -*- coding: utf-8 -*-
"""接入：把账号端口真的接到浏览器 / 命令行工具上。

锁好出口只说明配置就绪；端口上没有流量就等于没用上。
这一组盯三件事：脚本生成对不对、能不能拉起浏览器、
以及「端口上有没有连接」这个判断有没有读对内核的 /connections。
"""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, aiaccounts, launch, paths, purity, settings as settings_mod
from moor.app import App

JS = pathlib.Path(__file__).resolve().parent.parent / "ui" / "app.js"


class SlugTest(unittest.TestCase):
    def test_keeps_letters_digits_and_cjk(self):
        self.assertEqual(launch.slug("Claude 主号"), "Claude-主号")

    def test_folds_separators(self):
        self.assertEqual(launch.slug("a/b_c d"), "a-b-c-d")

    def test_caps_length(self):
        self.assertEqual(len(launch.slug("x" * 80)), 40)

    def test_empty_falls_back(self):
        self.assertEqual(launch.slug(""), "account")
        self.assertEqual(launch.slug("///"), "account")


class FindBrowserTest(unittest.TestCase):
    def test_override_wins(self):
        env = {"MOOR_BROWSER_PATH": "C:/x/brave.exe"}
        self.assertEqual(launch.find_browser("win32", exists=lambda p: True, env=env),
                         ("自定义", "C:/x/brave.exe"))

    def test_override_missing_is_not_guessed(self):
        env = {"MOOR_BROWSER_PATH": "C:/x/brave.exe"}
        self.assertEqual(launch.find_browser("win32", exists=lambda p: False, env=env), ("", ""))

    def test_windows_candidates_come_from_env_roots(self):
        env = {"PROGRAMFILES": "C:/PF", "LOCALAPPDATA": ""}
        kind, exe = launch.find_browser("win32", exists=lambda p: p.endswith("chrome.exe"), env=env)
        self.assertEqual(kind, "Chrome")
        # Path('C:/PF/...') 在 POSIX 上按 / 切（parts[0] == 'C:'），在 Windows 上
        # 才是 ('C:\\', 'PF') —— 断言不能依赖宿主怎么解析盘符。
        self.assertTrue(exe.replace("\\", "/").startswith("C:/PF/"), exe)
        self.assertTrue(exe.lower().endswith("chrome.exe"), exe)

    def test_nothing_found(self):
        self.assertEqual(launch.find_browser("linux", exists=lambda p: False, env={}), ("", ""))


class ArgsTest(unittest.TestCase):
    def test_args_point_at_the_port_and_a_private_profile(self):
        args = launch.browser_args(17991, "C:/data/browser/claude")
        joined = " ".join(args)
        self.assertIn("--proxy-server=http://127.0.0.1:17991", joined)
        self.assertIn("--user-data-dir=C:", joined)
        self.assertIn("--no-first-run", joined)

    def test_profile_dir_is_per_account(self):
        self.assertEqual(launch.browser_profile_dir("Claude 主号").name, "Claude-主号")


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.p1 = mock.patch.object(launch, "LAUNCH_DIR", root / "launchers")
        self.p1.start()

    def tearDown(self):
        self.p1.stop()
        self.tmp.cleanup()

    def test_browser_script_writes_the_args(self):
        path = launch.browser_script("Chrome", "C:/x/chrome.exe", 17891, "C:/data/browser/claude")
        text = path.read_text(encoding="utf-8")
        self.assertIn("17891", text)
        self.assertIn("chrome.exe", text)
        self.assertTrue(path.exists())

    def test_tool_script_carries_proxy_and_timezone(self):
        ok, path = launch.tool_script("claude", "JP", 17891, "Claude 主号")
        self.assertTrue(ok)
        text = Path(path).read_text(encoding="utf-8")
        self.assertIn("17891", text)
        self.assertIn("Asia/Tokyo", text)

    def test_tool_script_sets_both_proxy_cases(self):
        """大小写各一遍：只给大写时，只认小写的 MCP 子进程会漏直连。"""
        ok, path = launch.tool_script("codex", "US", 17893, "gpt-work")
        self.assertTrue(ok)
        text = Path(path).read_text(encoding="utf-8")
        for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            self.assertIn("http://127.0.0.1:17893", text)
            self.assertIn(name, text, "缺 %s" % name)
        low = [ln for ln in text.lower().splitlines() if "https_proxy" in ln]
        self.assertEqual(len(low), 2, "大写一行、小写一行")
        for ln in low:
            self.assertIn("127.0.0.1:17893", ln)

    def test_tool_script_rejects_unknown_tool(self):
        ok, msg = launch.tool_script("vim", "JP", 17891)
        self.assertFalse(ok)
        self.assertIn("未知工具", msg)

    def test_tool_script_needs_a_port(self):
        ok, msg = launch.tool_script("codex", "JP", 0)
        self.assertFalse(ok)
        self.assertIn("端口", msg)


class OpenNowTest(unittest.TestCase):
    def test_spawns_detached(self):
        calls = []
        ok = launch.open_now("C:/x/chrome.exe", ["--a"], spawn=lambda cmd, **kw: calls.append((cmd, kw)))
        self.assertTrue(ok)
        self.assertEqual(calls[0][0], ["C:/x/chrome.exe", "--a"])

    def test_failure_is_swallowed(self):
        def boom(cmd, **kw):
            raise OSError("no such file")
        self.assertFalse(launch.open_now("C:/nope.exe", [], spawn=boom))


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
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
        prof = aiaccounts.blank("claude", "anthropic", "Claude 主号")
        prof["locked_ip"] = "1.1.1.1"
        aiaccounts.ACCOUNTS.write_text(json.dumps({"version": 1, "profiles": [prof]}),
                                       encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class PortUsageTest(Harness):
    def test_counts_by_inbound_port(self):
        self.app.api.connections = lambda: {"connections": [
            {"metadata": {"inboundPort": 17891}},
            {"metadata": {"inboundPort": "17891"}},
            {"metadata": {"inboundPort": 17991}},
            {"metadata": {}},
            "junk",
        ]}
        usage = self.app.port_usage()
        self.assertEqual(usage.get(17891), 2)
        self.assertEqual(usage.get(17991), 1)

    def test_kernel_error_means_unknown(self):
        def boom():
            raise RuntimeError("内核没起")
        self.app.api.connections = boom
        self.assertEqual(self.app.port_usage(), {})


class AccessTest(Harness):
    def test_browser_opens_with_the_port(self):
        spawned = []
        with mock.patch.object(launch, "find_browser", return_value=("Chrome", "C:/x/chrome.exe")), \
             mock.patch.object(launch, "open_now",
                               side_effect=lambda exe, args, **kw: spawned.append((exe, args)) or True):
            ok, note = self.app.access("claude", "browser")
        self.assertTrue(ok)
        self.assertIn("Chrome", note)
        self.assertIn("端口", note)
        self.assertIn("--proxy-server", " ".join(spawned[0][1]))

    def test_no_browser_says_what_to_do(self):
        with mock.patch.object(launch, "find_browser", return_value=("", "")):
            ok, note = self.app.access("claude", "browser")
        self.assertFalse(ok)
        self.assertIn("MOOR_BROWSER_PATH", note)

    def test_tool_script_is_written(self):
        ok, note = self.app.access("claude", "claude")
        self.assertTrue(ok, note)
        self.assertIn("claude", note)

    def test_unknown_profile(self):
        ok, note = self.app.access("nope", "browser")
        self.assertFalse(ok)
        self.assertIn("找不到", note)

    def test_unknown_kind(self):
        ok, note = self.app.access("claude", "telnet")
        self.assertFalse(ok)
        self.assertIn("browser", note)

    def test_unlocked_profile_has_no_port(self):
        prof = aiaccounts.blank("fresh", "openai", "空的")
        aiaccounts.ACCOUNTS.write_text(json.dumps({"version": 1, "profiles": [prof]}),
                                       encoding="utf-8")
        app = App()
        app.api.alive = lambda *a, **k: False
        ok, note = app.access("fresh", "browser")
        self.assertFalse(ok)
        self.assertIn("锁定", note)


class TimezoneNoteTest(Harness):
    """浏览器窗口的时区取自系统 —— 出口和系统不在一个地区时必须说一句。"""

    def test_browser_note_warns_about_timezone(self):
        self.app._consist = lambda svc, loc: {"items": [{"key": "tz", "level": "warn",
                                                        "title": "系统时区与出口国差 13 小时",
                                                        "action": "align_tz"}], "score": 0}
        with mock.patch.object(launch, "find_browser", return_value=("Chrome", "C:/x/chrome.exe")), \
             mock.patch.object(launch, "open_now", return_value=True):
            ok, note = self.app.access("claude", "browser")
        self.assertTrue(ok)
        self.assertIn("系统时区与出口国差 13 小时", note)
        self.assertIn("对齐系统时区", note)

    def test_aligned_timezone_says_nothing(self):
        self.app._consist = lambda svc, loc: {"items": [{"key": "tz", "level": "info",
                                                        "title": "时区与出口一致"}], "score": 100}
        with mock.patch.object(launch, "find_browser", return_value=("Chrome", "C:/x/chrome.exe")), \
             mock.patch.object(launch, "open_now", return_value=True):
            ok, note = self.app.access("claude", "browser")
        self.assertNotIn("对齐", note)

    def test_no_region_falls_back_to_utc_note(self):
        self.app._loc_of = lambda prof: ""
        ok, note = self.app.access("claude", "claude")
        self.assertTrue(ok, note)
        self.assertIn("UTC", note)


class StateTest(Harness):
    def test_profile_carries_in_use_and_top_level_access(self):
        self.app.api.connections = lambda: {"connections": [{"metadata": {"inboundPort": 1}}]}
        with mock.patch.object(launch, "find_browser", return_value=("Chrome", "C:/x/chrome.exe")):
            state = self.app.state_view()
        prof = state["profiles"][0]
        self.assertIn("in_use", prof)
        self.assertIsInstance(prof["in_use"], int)
        self.assertEqual(state["access"]["browser"], "Chrome")
        self.assertIn("launchers", state["access"])


class WiringTest(unittest.TestCase):
    def test_webui_exposes_access(self):
        src = pathlib.Path(pathlib.Path(__file__).resolve().parent.parent
                           / "moor" / "webui.py").read_text(encoding="utf-8")
        self.assertIn('"/api/access"', src)
        self.assertIn("app.access(", src)

    def test_ui_has_the_how_to_group_and_lock_picker(self):
        src = JS.read_text(encoding="utf-8")
        self.assertIn("group('怎么用'", src)
        self.assertIn('data-act="use"', src)
        self.assertIn("'/api/access'", src)
        self.assertIn("kind: 'lockpick'", src)
        self.assertIn("data-act=\"lock-pick\"", src)
        self.assertIn("idealExit", src)
        self.assertIn("端口上的流量", src)

    def test_cards_are_joined(self):
        src = JS.read_text(encoding="utf-8")
        self.assertIn("ps.map(card).join('')", src)
        self.assertNotIn("ps.map(card) + addCard()", src)

    def test_plain_words_replace_jargon_on_buttons(self):
        src = JS.read_text(encoding="utf-8")
        self.assertNotIn(">锁定当前出口<", src)
        self.assertNotIn(">开始测绘<", src)

    def test_timezone_row_is_not_pro_only(self):
        src = JS.read_text(encoding="utf-8")
        self.assertIn("function tzRow(p)", src)
        self.assertIn("tzRow(p),", src)
        dict_src = (JS.parent / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('"系统时区"', dict_src)

    def test_note_lives_in_the_tooltip(self):
        src = JS.read_text(encoding="utf-8")
        self.assertIn('title="\' + esc(viewNote())', src)
        self.assertNotIn('class="modeNote">', src)


if __name__ == "__main__":
    unittest.main()
