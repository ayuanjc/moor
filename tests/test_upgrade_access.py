# -*- coding: utf-8 -*-
"""0.4.1 升级遗留两件事的回归测试（2026-11-29 评审）：

1. 0.3.3 / 0.4.0 按显示名建的浏览器配置目录要搬到按 id 的目录，升级不掉登录；
   旧版生成的启动脚本要就地重写（补上禁 WebRTC 直连），桌面快捷方式不断。
2. 「上次见到流量」要在后台巡检里采样并写进档案：窗口关着、只留托盘时也在记，
   重启也不忘。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, aiaccounts, launch, purity, settings as settings_mod
from moor.app import App

EXT = ".cmd" if launch.IS_WINDOWS else ".sh"
FAKE_BROWSER = ("Chrome", str(Path("C:/fake/chrome.exe")))


def prof(pid: str, name: str, locked: str = "1.1.1.1") -> dict:
    p = aiaccounts.blank(pid, "anthropic", name)
    p["locked_ip"] = locked
    return p


class Dirs(unittest.TestCase):
    """只测 launch 模块：临时目录里摆出旧版留下的样子。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.browser = root / "browser"
        self.launchers = root / "launchers"
        self.patches = [mock.patch.object(launch, "BROWSER_DIR", self.browser),
                        mock.patch.object(launch, "LAUNCH_DIR", self.launchers),
                        mock.patch.object(launch, "find_browser", return_value=FAKE_BROWSER)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def old_dir(self, name: str) -> Path:
        d = self.browser / launch.slug(name)
        (d / "Default").mkdir(parents=True)
        (d / "Default" / "Cookies").write_text("login", encoding="utf-8")
        return d


class MigrateDirsTest(Dirs):
    def test_old_name_dir_moves_to_id_dir_with_login(self):
        self.old_dir("Claude 主号")
        moved = launch.migrate_profile_dirs([prof("claude", "Claude 主号")])
        self.assertEqual(moved, [("Claude-主号", "claude")])
        self.assertEqual((self.browser / "claude" / "Default" / "Cookies").read_text(encoding="utf-8"),
                         "login", "登录态要跟着搬过来")
        self.assertFalse((self.browser / "Claude-主号").exists())

    def test_same_named_accounts_are_left_alone(self):
        """两个同名账号当年共用一个目录：分不清归谁，就不搬。"""
        self.old_dir("Claude")
        moved = launch.migrate_profile_dirs([prof("a", "Claude"), prof("b", "Claude")])
        self.assertEqual(moved, [])
        self.assertTrue((self.browser / "Claude").is_dir())

    def test_new_dir_with_content_wins(self):
        self.old_dir("Claude 主号")
        (self.browser / "claude").mkdir(parents=True)
        (self.browser / "claude" / "Cookies").write_text("new", encoding="utf-8")
        self.assertEqual(launch.migrate_profile_dirs([prof("claude", "Claude 主号")]), [])
        self.assertEqual((self.browser / "claude" / "Cookies").read_text(encoding="utf-8"), "new")

    def test_empty_new_dir_gives_way(self):
        """0.4.1 点按钮时会先建一个空的 id 目录 —— 它不该挡住旧目录搬过来。"""
        self.old_dir("Claude 主号")
        (self.browser / "claude").mkdir(parents=True)
        self.assertEqual(launch.migrate_profile_dirs([prof("claude", "Claude 主号")]),
                         [("Claude-主号", "claude")])
        self.assertTrue((self.browser / "claude" / "Default" / "Cookies").exists())

    def test_old_name_that_is_another_accounts_id_is_untouched(self):
        """账号 b 的显示名恰好是账号 a 的 id：那个目录是 a 的新目录，不能搬给 b。"""
        self.old_dir("alpha")
        moved = launch.migrate_profile_dirs([prof("alpha", "Alpha 号"), prof("b", "alpha")])
        self.assertEqual(moved, [])
        self.assertTrue((self.browser / "alpha" / "Default" / "Cookies").exists())

    def test_name_equal_to_id_needs_no_move(self):
        self.old_dir("claude")
        self.assertEqual(launch.migrate_profile_dirs([prof("claude", "claude")]), [])

    def test_no_browser_dir_is_fine(self):
        self.assertEqual(launch.migrate_profile_dirs([prof("claude", "Claude 主号")]), [])


class UpgradeScriptsTest(Dirs):
    def write(self, name: str, body: str) -> Path:
        self.launchers.mkdir(parents=True, exist_ok=True)
        p = self.launchers / (name + EXT)
        p.write_bytes(body.encode("utf-8"))
        return p

    def old_browser(self, name: str = "browser-Claude-主号", port: int = 17891) -> Path:
        # 0.4.0 的样子：有 Moor 标记、按显示名的目录、没有禁 WebRTC 那一行
        return self.write(name, "rem 由 Moor 生成：这个窗口只走 127.0.0.1:%d\n"
                                "start chrome --proxy-server=http://127.0.0.1:%d "
                                "--user-data-dir=C:/data/browser/Claude-主号\n" % (port, port))

    def run_upgrade(self, profiles, ports):
        return launch.upgrade_scripts(profiles, ports, lambda ip: "JP")

    def test_old_browser_script_is_rewritten_in_place(self):
        path = self.old_browser()
        done = self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891})
        self.assertEqual(done, [path.name])
        text = path.read_text(encoding="utf-8")
        self.assertIn("disable_non_proxied_udp", text, "旧快捷方式要补上禁 WebRTC 直连")
        self.assertIn(str(self.browser / "claude"), text, "配置目录改指按 id 的目录")
        self.assertIn("127.0.0.1:17891", text)

    def test_second_run_changes_nothing(self):
        self.old_browser()
        profiles, ports = [prof("claude", "Claude 主号")], {"claude": 17891}
        self.run_upgrade(profiles, ports)
        self.assertEqual(self.run_upgrade(profiles, ports), [], "已经是新版内容就不该再写")

    def test_old_tool_script_with_vpntray_marker_is_rewritten(self):
        path = self.write("claude-Claude-主号",
                          "rem ===== 由 VPN Tray 生成：只对本次会话生效 =====\n"
                          "set \"HTTPS_PROXY=http://127.0.0.1:17891\"\nclaude\n")
        done = self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891})
        self.assertEqual(done, [path.name])
        text = path.read_text(encoding="utf-8")
        self.assertIn("由 Moor 生成", text)
        self.assertNotIn("VPN Tray", text)
        self.assertIn("Asia/Tokyo", text, "时区按账号出口所在国重写")

    def test_script_with_only_uppercase_proxy_gains_lowercase(self):
        """0.4.2 生成的脚本只有大写代理变量：升级时要补上小写那一套。"""
        path = self.write("claude-Claude-主号",
                          "rem ===== 由 Moor 生成：只对本次会话生效 =====\n"
                          'set "HTTPS_PROXY=http://127.0.0.1:17891"\n'
                          'set "NO_PROXY=127.0.0.1,localhost,::1"\nclaude\n')
        done = self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891})
        self.assertEqual(done, [path.name])
        text = path.read_text(encoding="utf-8")
        # 宿主决定重写出来的语法：Windows 是 set "x=…"，POSIX 是 export x="…"。
        # 断言要盯「变量名 + 值」，不能盯某一种脚本的写法，否则本机绿、CI 红。
        self.assertRegex(text, r'https_proxy="?http://127\.0\.0\.1:17891')
        self.assertRegex(text, r'all_proxy="?http://127\.0\.0\.1:17891')
        self.assertRegex(text, r'no_proxy="?127\.0\.0\.1,localhost,::1')

    def test_handwritten_script_is_never_touched(self):
        body = "@echo off\nset HTTPS_PROXY=http://127.0.0.1:17891\nchrome\n"
        path = self.write("browser-mine", body)
        self.assertEqual(self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891}), [])
        self.assertEqual(path.read_text(encoding="utf-8"), body)

    def test_unknown_port_is_left_alone(self):
        path = self.old_browser(port=19999)
        before = path.read_bytes()
        self.assertEqual(self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891}), [])
        self.assertEqual(path.read_bytes(), before)

    def test_unlocked_account_is_left_alone(self):
        path = self.old_browser()
        before = path.read_bytes()
        self.assertEqual(self.run_upgrade([prof("claude", "Claude 主号", locked="")],
                                          {"claude": 17891}), [])
        self.assertEqual(path.read_bytes(), before)

    def test_no_browser_installed_skips_browser_scripts(self):
        path = self.old_browser()
        before = path.read_bytes()
        with mock.patch.object(launch, "find_browser", return_value=("", "")):
            self.assertEqual(self.run_upgrade([prof("claude", "Claude 主号")], {"claude": 17891}), [])
        self.assertEqual(path.read_bytes(), before)


class AppHarness(unittest.TestCase):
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
            mock.patch.object(launch, "find_browser", return_value=FAKE_BROWSER),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1", "MOOR_NO_TRAY": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps({
            "version": 1, "built_at": 1764320000, "nodes_ok": 2,
            "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "JP", "nodes": ["JP-1", "JP-2"]}},
            "node_map": {"JP-1": "1.1.1.1", "JP-2": "1.1.1.1"}, "failed": {},
        }), encoding="utf-8")
        self.write_profiles([prof("claude", "Claude 主号")])

    def write_profiles(self, profs):
        aiaccounts.ACCOUNTS.write_text(json.dumps({"version": 1, "profiles": profs}),
                                       encoding="utf-8")

    def open(self, connections=None) -> App:
        app = App()
        app.api.alive = lambda *a, **k: False
        conns = connections or []
        app.api.connections = lambda: {"connections": conns}
        return app

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def port(self, app: App) -> int:
        app._memo = (0, None)
        return app.state_view()["profiles"][0]["port"]


class StartupMigrationTest(AppHarness):
    def test_app_start_moves_old_browser_dir(self):
        old = launch.BROWSER_DIR / "Claude-主号" / "Default"
        old.mkdir(parents=True)
        (old / "Cookies").write_text("login", encoding="utf-8")
        self.open()
        self.assertTrue((launch.BROWSER_DIR / "claude" / "Default" / "Cookies").exists())

    def test_app_start_rewrites_old_script(self):
        launch.LAUNCH_DIR.mkdir(parents=True)
        path = launch.LAUNCH_DIR / ("browser-Claude-主号" + EXT)
        # 端口要和档案对上：先开一次 App 让端口落盘，再摆旧脚本
        port = self.port(self.open())
        path.write_bytes(("rem 由 Moor 生成\nstart chrome --proxy-server=http://127.0.0.1:%d\n"
                          % port).encode("utf-8"))
        self.open()
        self.assertIn("disable_non_proxied_udp", path.read_text(encoding="utf-8"))

    def test_upgrade_failure_does_not_stop_startup(self):
        with mock.patch.object(launch, "migrate_profile_dirs", side_effect=OSError("boom")):
            app = self.open()
        self.assertIsNotNone(app.state_view())


class SeenPersistTest(AppHarness):
    def traffic(self, port: int):
        return [{"metadata": {"inboundPort": port}}]

    def test_background_sample_writes_last_used_at(self):
        app = self.open()
        port = self.port(app)
        app.api.connections = lambda: {"connections": self.traffic(port)}
        app._sample_ports(persist=True)
        saved = json.loads(aiaccounts.ACCOUNTS.read_text(encoding="utf-8"))["profiles"][0]
        self.assertGreater(int(saved.get("last_used_at") or 0), 0)

    def test_restart_remembers_it(self):
        """用了一天、窗口没开过、重启 —— 打开界面不该说「还没接上」。"""
        app = self.open()
        port = self.port(app)
        app.api.connections = lambda: {"connections": self.traffic(port)}
        app._sample_ports(persist=True)
        again = self.open()                       # 重启：没有任何连接
        again._memo = (0, None)
        row = again.state_view()["profiles"][0]
        self.assertEqual(row["in_use"], 0)
        self.assertIsNotNone(row["in_use_ago"])

    def test_ui_poll_does_not_write_the_file(self):
        """写盘只走后台线程：界面线程只更新内存，免得两个线程同时写 accounts.json。"""
        app = self.open()
        port = self.port(app)
        app.api.connections = lambda: {"connections": self.traffic(port)}
        before = aiaccounts.ACCOUNTS.read_bytes()
        app._memo = (0, None)
        self.assertEqual(app.state_view()["profiles"][0]["in_use_ago"], 0)
        self.assertEqual(aiaccounts.ACCOUNTS.read_bytes(), before)

    def test_persist_is_throttled(self):
        app = self.open()
        port = self.port(app)
        app.api.connections = lambda: {"connections": self.traffic(port)}
        app._sample_ports(persist=True)
        first = aiaccounts.ACCOUNTS.read_bytes()
        app._sample_ports(persist=True)
        self.assertEqual(aiaccounts.ACCOUNTS.read_bytes(), first, "十分钟内不重复写盘")

    def test_dirty_last_used_at_is_ignored(self):
        p = prof("claude", "Claude 主号")
        p["last_used_at"] = "昨天"
        self.write_profiles([p])
        app = self.open()
        app._memo = (0, None)
        self.assertIsNone(app.state_view()["profiles"][0]["in_use_ago"])

    def test_loop_samples_even_without_ui(self):
        app = self.open()
        calls = []
        app._sample_ports = lambda persist=False: calls.append(persist) or {}
        app.kernel.running = lambda: True
        app.sticky.tick = lambda: {}
        app._stop.wait = lambda *_: app._stop.set() or True
        app._loop()
        self.assertEqual(calls, [True], "后台巡检每轮都要采样，并且由它负责写盘")


if __name__ == "__main__":
    unittest.main()

class ProfileDirTest(Dirs):
    """同名账号共用旧目录时不能把人踢下线：该回退到旧目录就回退。"""

    def test_missing_dirs_creates_the_id_one(self):
        self.assertEqual(launch.profile_dir_for("claude", "Claude 主号").name, "claude")
        self.assertTrue((self.browser / "claude").is_dir())

    def test_migrated_id_dir_with_content_wins(self):
        self.old_dir("Claude 主号")
        (self.browser / "claude" / "Default").mkdir(parents=True)
        (self.browser / "claude" / "Default" / "Cookies").write_text("new", encoding="utf-8")
        self.assertEqual(launch.profile_dir_for("claude", "Claude 主号"), self.browser / "claude")

    def test_shared_legacy_dir_is_used_when_id_dir_is_empty(self):
        """两个同名账号：迁移判定分不清归谁、原地没搬 —— 那就继续用旧目录，登录态在。"""
        self.old_dir("Dup")
        (self.browser / "dup-a").mkdir(parents=True)       # 空壳，别拿它当答案
        self.assertEqual(launch.profile_dir_for("dup_a", "Dup"), self.browser / "Dup")

    def test_shared_account_script_keeps_the_legacy_dir(self):
        self.old_dir("Dup")
        self.launchers.mkdir(parents=True, exist_ok=True)
        path = self.launchers / ("browser-dup" + EXT)
        path.write_bytes(("rem 由 Moor 生成：这个窗口只走 127.0.0.1:17892\n"
                          "start chrome --proxy-server=http://127.0.0.1:17892 "
                          "--user-data-dir=C:/data/browser/Dup\n").encode("utf-8"))
        done = self.run_upgrade([prof("dup_a", "Dup", "2.2.2.2")], {"dup_a": 17892})
        self.assertEqual(done, [path.name])
        text = path.read_text(encoding="utf-8")
        self.assertIn("disable_non_proxied_udp", text)
        self.assertIn(str(self.browser / "Dup"), text, "旧目录里还有登录态，别指向空的 dup-a")
        self.assertNotIn(str(self.browser / "dup-a"), text)

    def test_app_wiring_uses_profile_dir_for(self):
        src = (Path(__file__).resolve().parents[1] / "moor" / "app.py").read_text(encoding="utf-8")
        self.assertIn("launch.profile_dir_for(key", src)

    def run_upgrade(self, profiles, ports):
        return launch.upgrade_scripts(profiles, ports, lambda ip: "JP")
