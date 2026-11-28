# -*- coding: utf-8 -*-
"""开机自启：意图在 settings，实况在注册表，两者必须能对账。

全部用注入的后端（字典假注册表），不碰真实 HKCU —— 跑测试把用户的开机项改掉
是最不该发生的事故。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run as run_mod
from moor import autostart, settings as settings_mod
from moor.app import App


class FakeRegistry:
    """够用的假注册表：读写删 + 调用记录。"""

    def __init__(self, value: str = "") -> None:
        self.value = value
        self.calls: list = []

    def read(self) -> str:
        return self.value

    def write(self, command: str) -> tuple[bool, str]:
        self.calls.append(("write", command))
        self.value = command
        return True, ""

    def erase(self) -> tuple[bool, str]:
        self.calls.append(("erase",))
        self.value = ""
        return True, ""


class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "run.py").write_text("", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_frozen_uses_exe_and_quiet(self):
        exe = self.root / "Moor.exe"
        with mock.patch.object(autostart.sys, "frozen", True, create=True), \
                mock.patch.object(autostart.sys, "executable", str(exe)):
            cmd = autostart.launch_command()
        self.assertIn(str(exe), cmd)
        self.assertTrue(cmd.endswith(autostart.QUIET))

    def test_source_prefers_pythonw(self):
        py = self.root / "python.exe"
        pyw = self.root / "pythonw.exe"
        py.write_text("", encoding="utf-8")
        pyw.write_text("", encoding="utf-8")
        with mock.patch.object(autostart.sys, "frozen", False, create=True), \
                mock.patch.object(autostart.sys, "executable", str(py)), \
                mock.patch.object(autostart.paths, "ROOT", self.root):
            cmd = autostart.launch_command()
        self.assertIn("pythonw.exe", cmd)
        self.assertIn("run.py", cmd)

    def test_source_falls_back_when_no_pythonw(self):
        py = self.root / "python.exe"
        py.write_text("", encoding="utf-8")
        with mock.patch.object(autostart.sys, "frozen", False, create=True), \
                mock.patch.object(autostart.sys, "executable", str(py)), \
                mock.patch.object(autostart.paths, "ROOT", self.root):
            cmd = autostart.launch_command()
        self.assertIn("python.exe", cmd)
        self.assertNotIn("pythonw", cmd)

    def test_source_without_run_py_is_empty(self):
        empty = self.root / "sub"
        empty.mkdir()
        with mock.patch.object(autostart.sys, "frozen", False, create=True), \
                mock.patch.object(autostart.paths, "ROOT", empty):
            self.assertEqual(autostart.launch_command(), "")


class ReadWriteTest(unittest.TestCase):
    def test_roundtrip(self):
        reg = FakeRegistry()
        self.assertEqual(autostart.read(reg), "")
        self.assertEqual(autostart.write('"Moor.exe" --quiet', reg), (True, ""))
        self.assertEqual(autostart.read(reg), '"Moor.exe" --quiet')
        self.assertEqual(autostart.erase(reg), (True, ""))
        self.assertEqual(autostart.read(reg), "")

    def test_write_rejects_empty_command(self):
        reg = FakeRegistry()
        ok, why = autostart.write("", reg)
        self.assertFalse(ok)
        self.assertIn("空", why)
        self.assertEqual(reg.calls, [])

    def test_no_backend_reports_unsupported(self):
        with mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}):
            self.assertFalse(autostart.write("x", None)[0])
            self.assertFalse(autostart.erase(None)[0])
            self.assertEqual(autostart.read(None), "")


class SyncTest(unittest.TestCase):
    def test_off_without_entry_does_nothing(self):
        reg = FakeRegistry()
        self.assertEqual(autostart.sync(False, reg), (True, ""))
        self.assertEqual(reg.calls, [])

    def test_off_removes_existing(self):
        reg = FakeRegistry('"old" --quiet')
        self.assertEqual(autostart.sync(False, reg), (True, ""))
        self.assertEqual(reg.calls, [("erase",)])
        self.assertEqual(reg.value, "")

    def test_on_writes_current_command(self):
        reg = FakeRegistry()
        with mock.patch.object(autostart, "launch_command", return_value='"Moor.exe" --quiet'):
            self.assertEqual(autostart.sync(True, reg), (True, ""))
        self.assertEqual(reg.value, '"Moor.exe" --quiet')

    def test_on_repairs_stale_command(self):
        reg = FakeRegistry('"D:\\old\\Moor.exe" --quiet')
        with mock.patch.object(autostart, "launch_command", return_value='"E:\\new\\Moor.exe" --quiet'):
            self.assertEqual(autostart.sync(True, reg), (True, ""))
        self.assertIn("new", reg.value)

    def test_on_when_already_correct_does_not_rewrite(self):
        cmd = '"Moor.exe" --quiet'
        reg = FakeRegistry(cmd)
        with mock.patch.object(autostart, "launch_command", return_value=cmd):
            self.assertEqual(autostart.sync(True, reg), (True, ""))
        self.assertEqual(reg.calls, [])

    def test_on_without_command_fails(self):
        reg = FakeRegistry()
        with mock.patch.object(autostart, "launch_command", return_value=""):
            ok, why = autostart.sync(True, reg)
        self.assertFalse(ok)
        self.assertIn("可执行文件", why)
        self.assertEqual(reg.calls, [])

    def test_on_without_backend_fails_but_off_is_fine(self):
        with mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}):
            self.assertEqual(autostart.sync(False, None), (True, ""))
            ok, why = autostart.sync(True, None)
        self.assertFalse(ok)
        self.assertIn("不支持", why)


class StateTest(unittest.TestCase):
    def test_matches_intent(self):
        cmd = '"Moor.exe" --quiet'
        reg = FakeRegistry(cmd)
        with mock.patch.object(autostart, "launch_command", return_value=cmd):
            st = autostart.state(True, reg)
        self.assertTrue(st["supported"])
        self.assertTrue(st["intent"] and st["enabled"])
        self.assertFalse(st["drift"])

    def test_intent_on_but_missing_entry_drifts(self):
        with mock.patch.object(autostart, "launch_command", return_value='"Moor.exe" --quiet'):
            st = autostart.state(True, FakeRegistry())
        self.assertFalse(st["enabled"])
        self.assertTrue(st["drift"])

    def test_intent_off_but_entry_present_drifts(self):
        with mock.patch.object(autostart, "launch_command", return_value='"Moor.exe" --quiet'):
            st = autostart.state(False, FakeRegistry('"Moor.exe" --quiet'))
        self.assertTrue(st["enabled"])
        self.assertTrue(st["drift"])

    def test_stale_path_drifts(self):
        with mock.patch.object(autostart, "launch_command", return_value='"E:\\new\\Moor.exe" --quiet'):
            st = autostart.state(True, FakeRegistry('"D:\\old\\Moor.exe" --quiet'))
        self.assertTrue(st["drift"])
        self.assertEqual(st["expected"], '"E:\\new\\Moor.exe" --quiet')

    def test_unsupported_backend(self):
        with mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}):
            st = autostart.state(False, None)
        self.assertFalse(st["supported"])
        self.assertFalse(st["enabled"])


class AppWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", self.root / "settings.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1"}),
        ]
        for p in self.patches:
            p.start()
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_enable_records_intent_only_after_success(self):
        with mock.patch.object(autostart, "supported", return_value=True), \
                mock.patch.object(autostart, "sync", return_value=(True, "")):
            ok, note = self.app.set_autostart(True)
        self.assertTrue(ok)
        self.assertIn("开机", note)
        self.assertTrue(self.app.settings.get("autostart"))

    def test_failure_does_not_change_intent(self):
        with mock.patch.object(autostart, "supported", return_value=True), \
                mock.patch.object(autostart, "sync", return_value=(False, "写注册表失败：拒绝访问")):
            ok, why = self.app.set_autostart(True)
        self.assertFalse(ok)
        self.assertIn("拒绝访问", why)
        self.assertFalse(self.app.settings.get("autostart"))

    def test_unsupported_platform_refuses(self):
        with mock.patch.object(autostart, "supported", return_value=False):
            ok, why = self.app.set_autostart(True)
        self.assertFalse(ok)
        self.assertIn("Windows", why)

    def test_disable_clears_intent(self):
        with mock.patch.object(autostart, "supported", return_value=True), \
                mock.patch.object(autostart, "sync", return_value=(True, "")):
            self.app.set_autostart(True)
            ok, _ = self.app.set_autostart(False)
        self.assertTrue(ok)
        self.assertFalse(self.app.settings.get("autostart"))

    def test_state_view_exposes_autostart(self):
        st = self.app.state_view()
        self.assertIn("autostart", st)
        for key in ("supported", "intent", "enabled", "command", "expected", "drift"):
            self.assertIn(key, st["autostart"])


class QuietFlagTest(unittest.TestCase):
    def test_quiet_variants(self):
        self.assertTrue(run_mod._quiet(["--quiet"]))
        self.assertTrue(run_mod._quiet(["-q"]))
        self.assertFalse(run_mod._quiet([]))
        self.assertFalse(run_mod._quiet(["--other"]))


if __name__ == "__main__":
    unittest.main()
