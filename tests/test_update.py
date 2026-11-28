# -*- coding: utf-8 -*-
"""检查更新与自更新，外加「自检」独立页的接线。

更新是少数会主动联网的功能，所以三条底线都要用测试钉住：
- 版本比较不能把 0.3.10 判成比 0.3.9 小；
- 探不到、限流、回的不是 JSON，都只是「不知道」，不能变成异常；
- 不能自更新的环境（源码、macOS）不能假装能，必须老老实实打开下载页。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, paths, purity, settings as settings_mod, update
from moor.app import App

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")


def release(version: str = "0.4.0", assets=None) -> str:
    return json.dumps({
        "tag_name": "v" + version,
        "html_url": "https://github.com/ayuanjc/moor/releases/tag/v" + version,
        "body": "notes",
        "published_at": "2026-12-01T00:00:00Z",
        "assets": assets if assets is not None else [
            {"name": "Moor-%s-win64.zip" % version, "size": 100, "browser_download_url": "https://x/win.zip"},
            {"name": "Moor-%s-macos-arm64.zip" % version, "size": 90, "browser_download_url": "https://x/mac.zip"},
            {"name": "Moor-%s-win64.zip.sha256" % version, "size": 64, "browser_download_url": "https://x/win.sha256"},
        ],
    })


class VersionTest(unittest.TestCase):
    def test_parses_common_shapes(self):
        self.assertEqual(update.parse_version("v0.3.2"), (0, 3, 2))
        self.assertEqual(update.parse_version("0.3"), (0, 3, 0))
        self.assertEqual(update.parse_version("v1.2.3-beta"), (1, 2, 3))

    def test_garbage_is_empty(self):
        self.assertEqual(update.parse_version(""), ())
        self.assertEqual(update.parse_version(None), ())

    def test_newer_compares_numbers_not_strings(self):
        self.assertTrue(update.newer("0.3.10", "0.3.9"))
        self.assertFalse(update.newer("0.3.9", "0.3.10"))
        self.assertFalse(update.newer("0.3.2", "0.3.2"))
        self.assertFalse(update.newer("0.2.9", "0.3.0"))
        self.assertFalse(update.newer("", "0.3.0"))


class PlatformTest(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(update.platform_key("win32"), "win64")

    def test_macos_archs(self):
        self.assertEqual(update.platform_key("darwin", "arm64"), "macos-arm64")
        self.assertEqual(update.platform_key("darwin", "x86_64"), "macos-x64")

    def test_linux(self):
        self.assertEqual(update.platform_key("linux", "x86_64"), "linux")


class AssetTest(unittest.TestCase):
    ASSETS = json.loads(release())["assets"]

    def test_picks_the_zip_for_the_platform(self):
        self.assertEqual(update.pick_asset(self.ASSETS, "win64")["name"], "Moor-0.4.0-win64.zip")
        self.assertEqual(update.pick_asset(self.ASSETS, "macos-arm64")["name"], "Moor-0.4.0-macos-arm64.zip")

    def test_skips_non_zip_assets(self):
        self.assertIsNone(update.pick_asset(
            [{"name": "Moor-0.4.0-win64.zip.sha256", "browser_download_url": "u"}], "win64"))

    def test_missing_platform_returns_none(self):
        self.assertIsNone(update.pick_asset(self.ASSETS, "linux"))
        self.assertIsNone(update.pick_asset([], "win64"))


class CheckTest(unittest.TestCase):
    def fetch(self, code, text):
        return lambda url, timeout: (code, text)

    def test_new_version_available(self):
        out = update.check(current="0.3.2", fetch=self.fetch(200, release()), key="win64")
        self.assertTrue(out["ok"])
        self.assertTrue(out["available"])
        self.assertEqual(out["latest"], "0.4.0")
        self.assertEqual(out["asset"]["name"], "Moor-0.4.0-win64.zip")
        self.assertTrue(out["page"].endswith("/v0.4.0"))

    def test_same_version_is_not_an_update(self):
        out = update.check(current="0.4.0", fetch=self.fetch(200, release()), key="win64")
        self.assertTrue(out["ok"])
        self.assertFalse(out["available"])

    def test_older_release_does_not_downgrade(self):
        out = update.check(current="0.9.0", fetch=self.fetch(200, release()), key="win64")
        self.assertFalse(out["available"])

    def test_errors_are_reported_not_raised(self):
        cases = {
            404: "还没有发布过版本",
            403: "限流",
            500: "HTTP 500",
        }
        for code, want in cases.items():
            out = update.check(current="0.3.2", fetch=self.fetch(code, ""), key="win64")
            self.assertFalse(out["ok"])
            self.assertEqual(out["available"], False)
            self.assertIn(want, out["error"])

    def test_bad_json(self):
        out = update.check(current="0.3.2", fetch=self.fetch(200, "not json"), key="win64")
        self.assertFalse(out["ok"])
        self.assertIn("JSON", out["error"])

    def test_network_failure(self):
        def boom(url, timeout):
            raise OSError("no route")
        out = update.check(current="0.3.2", fetch=boom, key="win64")
        self.assertFalse(out["ok"])
        self.assertIn("连不上", out["error"])

    def test_available_without_an_asset_for_this_platform(self):
        out = update.check(current="0.3.2", fetch=self.fetch(200, release()), key="linux")
        self.assertTrue(out["available"])
        self.assertIsNone(out["asset"])
        self.assertIn("linux", out["error"])


class ScriptTest(unittest.TestCase):
    def test_script_waits_for_exit_then_replaces_and_restarts(self):
        bat = update.install_script(Path("C:/tmp/a.zip"), Path("C:/app/Moor-0.3.2"))
        self.assertIn(":wait", bat)
        self.assertIn("tasklist /fi", bat)
        self.assertIn("Expand-Archive", bat)
        self.assertIn("Copy-Item", bat)
        self.assertIn('start "" "C:\\app\\Moor-0.3.2\\Moor.exe"', bat)
        self.assertIn('del "%~f0"', bat)      # 自己收拾自己
        self.assertIn("\r\n", bat)            # cmd 只认 CRLF

    def test_apply_refuses_off_windows(self):
        with tempfile.TemporaryDirectory() as d:
            zip_path = Path(d) / "a.zip"
            zip_path.write_bytes(b"PK")
            ok, note = update.apply(zip_path, Path(d) / "app", platform="darwin")
            self.assertFalse(ok)
            self.assertIn("不自动替换", note)
            self.assertFalse((Path(d) / "moor-update.bat").exists())


class ApplyTest(unittest.TestCase):
    def test_apply_spawns_the_batch(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            zip_path = Path(d) / "Moor-0.4.0-win64.zip"
            zip_path.write_bytes(b"PK")
            ok, note = update.apply(zip_path, Path(d) / "app", spawn=calls.append, platform="win32")
            bat = Path(d) / "moor-update.bat"
            self.assertTrue(ok)
            self.assertIn("已就绪", note)
            self.assertTrue(bat.exists())
            self.assertEqual(calls, [["cmd", "/c", str(bat)]])

    def test_can_self_update_only_for_packaged_windows(self):
        self.assertTrue(update.can_self_update(frozen=True, platform="win32"))
        self.assertFalse(update.can_self_update(frozen=True, platform="darwin"))
        self.assertFalse(update.can_self_update(frozen=False, platform="win32"))


class SettingsTest(unittest.TestCase):
    def test_defaults(self):
        self.assertIs(settings_mod.DEFAULTS["update_check"], True)
        self.assertEqual(settings_mod.DEFAULTS["update_checked_at"], 0)
        self.assertEqual(settings_mod.DEFAULTS["update_latest"], "")


class FakeThread:
    last = None

    def __init__(self, target=None, args=(), name="", daemon=False):
        self.target, self.args, self.name = target, args, name
        FakeThread.last = self

    def start(self):
        return None


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1", "MOOR_NO_TRAY": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps({
            "version": 1, "built_at": 1764320000, "nodes_ok": 1,
            "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "SG", "nodes": ["SG-1"]}},
            "node_map": {"SG-1": "1.1.1.1"},
        }), encoding="utf-8")
        self.app = App()
        self.app.api.alive = False
        self.app._notify = lambda *a, **k: None

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()


class AppUpdateTest(Harness):
    def test_state_exposes_update_block(self):
        block = self.app.state_view()["update"]
        for key in ("current", "latest", "available", "page", "asset", "asset_size",
                    "checked_at", "checking", "can_apply", "auto", "error", "note"):
            self.assertIn(key, block)
        self.assertEqual(block["current"], self.app.state_view()["version"])
        self.assertIs(block["auto"], True)

    def test_check_spawns_a_named_thread(self):
        with mock.patch.object(threading, "Thread", FakeThread):
            ok, note = self.app.check_update(force=True)
        self.assertTrue(ok)
        self.assertEqual(FakeThread.last.name, "moor-update")
        self.assertEqual(FakeThread.last.args, (True,))
        self.assertTrue(self.app.state_view()["update"]["checking"])

    def test_daily_cooldown_when_not_forced(self):
        app = self.app
        app._update = {"latest": "0.3.2"}
        app.settings.set(update_checked_at=1)
        with mock.patch("moor.app.time.time", return_value=100.0):
            ok, note = app.check_update()
        self.assertFalse(ok)
        self.assertIn("今天", note)

    def test_check_records_result_and_persists(self):
        app = self.app
        res = update.check(current="0.3.2", fetch=lambda u, t: (200, release()), key="win64")
        with mock.patch.object(update, "check", return_value=res):
            app._check_update_run(True)
        self.assertTrue(app.update_state()["available"])
        self.assertEqual(app.settings.get("update_latest"), "0.4.0")
        self.assertGreater(int(app.settings.get("update_checked_at") or 0), 0)

    def test_apply_needs_a_checked_asset(self):
        ok, note = self.app.apply_update()
        self.assertFalse(ok)
        self.assertIn("先检查更新", note)

    def test_download_failure_is_reported(self):
        app = self.app
        app._update = {"asset": {"name": "a.zip", "url": "https://x/a.zip"}}
        with mock.patch.object(update, "download", side_effect=OSError("断网")):
            ok, note = app.apply_update()
        self.assertFalse(ok)
        self.assertIn("下载失败", note)
        self.assertIn("下载失败", app.update_state()["note"])

    def test_source_mode_opens_the_page_instead_of_replacing(self):
        app = self.app
        app._update = {"asset": {"name": "a.zip", "url": "https://x/a.zip"},
                       "page": "https://github.com/ayuanjc/moor/releases/tag/v0.4.0"}
        with mock.patch.object(update, "download", return_value=Path(self.tmp.name) / "a.zip"), \
                mock.patch.object(update, "can_self_update", return_value=False), \
                mock.patch.object(update, "open_page", return_value=True) as opener:
            ok, note = app.apply_update()
        self.assertFalse(ok)
        opener.assert_called_once()
        self.assertIn("下载页", note)


class UISourceTest(unittest.TestCase):
    def test_settings_page_has_an_update_row(self):
        self.assertIn("function updateRow(", APP_JS)
        self.assertIn("updateRow(S && S.update)", APP_JS)
        self.assertIn('data-act="update-check"', APP_JS)
        self.assertIn('data-act="update-apply"', APP_JS)
        self.assertIn("'/api/update'", APP_JS)

    def test_self_check_has_its_own_page(self):
        self.assertIn("function viewCheck(", APP_JS)
        self.assertIn("{ k: 'check', t: '自检'", APP_JS)
        self.assertIn("route === 'check'", APP_JS)
        # 设置页不再背着这一坨
        self.assertNotIn("group('浏览器自检'", APP_JS)

    def test_english_dictionary_covers_the_new_strings(self):
        i18n = (ROOT / "ui" / "i18n.js").read_text(encoding="utf-8")
        for key in ('"检查更新":', '"下载并更新":', '"去下载":', '"浏览器侧":', '"谁管什么":'):
            self.assertIn(key, i18n)
        self.assertIn("Up to date (online v$1)", i18n)


if __name__ == "__main__":
    unittest.main()
