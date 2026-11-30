"""平台适配的单元测试：路径、内核启动标志、POSIX 分支。

这些用例全部不碰真实注册表、不真起进程、不发网络请求 —— 只用注入/打桩,
因为「在 macOS 上能不能起」没法在 CI 里装一台 macOS。
"""
from __future__ import annotations

import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import disguise, kernel, paths


class PathsPlatformTest(unittest.TestCase):
    def test_kernel_exe_name(self):
        self.assertEqual(paths.kernel_exe_name("win32"), "mihomo.exe")
        self.assertEqual(paths.kernel_exe_name("darwin"), "mihomo")
        self.assertEqual(paths.kernel_exe_name("linux"), "mihomo")

    def test_windows_uses_localappdata(self):
        got = paths.app_data_dir("win32", {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"},
                                 Path(r"C:\Users\x"))
        self.assertEqual(got, Path(r"C:\Users\x\AppData\Local") / "Moor")

    def test_windows_without_localappdata_falls_back_to_home(self):
        got = paths.app_data_dir("win32", {}, Path(r"C:\Users\x"))
        self.assertEqual(got, Path(r"C:\Users\x") / "Moor")

    def test_macos_convention(self):
        got = paths.app_data_dir("darwin", {}, Path("/Users/x"))
        self.assertEqual(got, Path("/Users/x/Library/Application Support/Moor"))

    def test_linux_xdg_absolute(self):
        # 用当前平台的真绝对路径：Windows 上 "/home/x" 没有盘符，不算绝对
        abs_xdg = Path(tempfile.gettempdir()) / "xdg-share"
        got = paths.app_data_dir("linux", {"XDG_DATA_HOME": str(abs_xdg)}, Path("/home/x"))
        self.assertEqual(got, abs_xdg / "moor")

    def test_linux_xdg_relative_is_ignored(self):
        # XDG 规范只认绝对路径；相对值会让数据目录跟着 cwd 漂
        got = paths.app_data_dir("linux", {"XDG_DATA_HOME": "rel/dir"}, Path("/home/x"))
        self.assertEqual(got, Path("/home/x/.local/share/moor"))

    def test_linux_default(self):
        got = paths.app_data_dir("linux", {}, Path("/home/x"))
        self.assertEqual(got, Path("/home/x/.local/share/moor"))

    def test_module_constants_follow_platform(self):
        # 本机是 Windows：MIHOMO 必须还是 .exe，回退目录必须在 LOCALAPPDATA 下
        self.assertEqual(paths.MIHOMO.name, paths.kernel_exe_name())
        self.assertTrue(str(paths.MIHOMO).endswith(".exe") or os.name != "nt")

    def test_find_kernel_prefers_override(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "mihomo"
            fake.write_bytes(b"x")
            self.assertEqual(paths.find_kernel(str(fake)), fake)

    def test_find_kernel_ignores_missing_override(self):
        got = paths.find_kernel(str(Path(tempfile.gettempdir()) / "no-such-mihomo-xyz"))
        self.assertIsInstance(got, Path)


class SpawnFlagsTest(unittest.TestCase):
    def test_windows_hides_console(self):
        self.assertEqual(kernel.spawn_flags("nt"), kernel.CREATE_NO_WINDOW)

    def test_windows_kernel_gets_own_group(self):
        self.assertEqual(kernel.spawn_flags("nt", group=True),
                         kernel.CREATE_NO_WINDOW | kernel.CREATE_NEW_PROCESS_GROUP)

    def test_posix_must_be_zero(self):
        # POSIX 上 creationflags 只能是 0，否则 Popen 直接抛 ValueError
        self.assertEqual(kernel.spawn_flags("posix"), 0)
        self.assertEqual(kernel.spawn_flags("darwin", group=True), 0)

    def test_popen_uses_spawn_flags(self):
        src = Path(kernel.__file__).read_text(encoding="utf-8")
        self.assertIn("creationflags=spawn_flags(group=True)", src)
        self.assertNotIn("creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP", src)


class _FakeRun:
    """假的 subprocess.run：按命令名回放预置输出。"""

    def __init__(self, table):
        self.table = table
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        out = self.table.get(cmd[0])
        if isinstance(out, Exception):
            raise out
        return mock.Mock(stdout=(out or "").encode("utf-8"))


class PosixOwnerTest(unittest.TestCase):
    def test_lsof_output(self):
        fake = _FakeRun({"lsof": "4321\n", "ps": "/opt/mihomo/mihomo -d /tmp\n"})
        with mock.patch.object(kernel, "IS_WINDOWS", False), \
             mock.patch.object(kernel.subprocess, "run", fake):
            self.assertEqual(kernel.port_owner_hint(7890), "PID 4321 mihomo")
        self.assertEqual(fake.calls[0][:3], ["lsof", "-nP", "-iTCP:7890"])

    def test_ss_fallback(self):
        fake = _FakeRun({
            "lsof": OSError("no lsof"),
            "ss": 'LISTEN 0 4096 127.0.0.1:7890 0.0.0.0:* users:(("mihomo",pid=99,fd=6))\n',
            "ps": "",
        })
        with mock.patch.object(kernel, "IS_WINDOWS", False), \
             mock.patch.object(kernel.subprocess, "run", fake):
            self.assertEqual(kernel.port_owner_hint(7890), "PID 99")

    def test_neither_tool(self):
        fake = _FakeRun({"lsof": OSError("no lsof"), "ss": OSError("no ss")})
        with mock.patch.object(kernel, "IS_WINDOWS", False), \
             mock.patch.object(kernel.subprocess, "run", fake):
            self.assertEqual(kernel.port_owner_hint(7890), "")

    def test_exe_posix_proc_first(self):
        with mock.patch.object(kernel.os, "readlink", return_value="/opt/mihomo/mihomo"):
            self.assertEqual(kernel._exe_posix("123"), "/opt/mihomo/mihomo")

    def test_exe_posix_ps_fallback(self):
        fake = _FakeRun({"ps": "  /usr/bin/mihomo -d /tmp \n"})
        with mock.patch.object(kernel.os, "readlink", side_effect=OSError("no proc")), \
             mock.patch.object(kernel.subprocess, "run", fake):
            self.assertEqual(kernel._exe_posix("123"), "/usr/bin/mihomo")


class KillPidTest(unittest.TestCase):
    def test_posix_uses_sigkill(self):
        with mock.patch.object(kernel, "IS_WINDOWS", False), \
             mock.patch.object(kernel.os, "kill") as kill:
            kernel._kill_pid("4321")
        kill.assert_called_once_with(4321, getattr(signal, "SIGKILL", signal.SIGTERM))

    def test_windows_uses_taskkill(self):
        with mock.patch.object(kernel, "IS_WINDOWS", True), \
             mock.patch.object(kernel.subprocess, "run") as run:
            kernel._kill_pid("4321")
        self.assertEqual(list(run.call_args[0][0]), ["taskkill", "/F", "/PID", "4321"])

    def test_bad_pid_is_swallowed(self):
        with mock.patch.object(kernel, "IS_WINDOWS", False), \
             mock.patch.object(kernel.os, "kill", side_effect=ProcessLookupError("gone")):
            kernel._kill_pid("4321")  # 不抛就算过

    def test_foreign_process_not_killed(self):
        with mock.patch.object(kernel.subprocess, "run") as run:
            kernel._kill_pid_from_hint("PID 4321 clash-verge.exe")
        run.assert_not_called()


@unittest.skipIf(os.name == "nt", "Windows 的文件模式不表达可执行位")
class EnsureExecutableTest(unittest.TestCase):
    def test_posix_adds_exec_bit(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mihomo"
            f.write_bytes(b"x")
            f.chmod(0o644)
            with mock.patch.object(kernel, "MIHOMO", f), \
                 mock.patch.object(kernel, "IS_WINDOWS", False):
                kernel._ensure_executable()
            self.assertTrue(f.stat().st_mode & 0o111)

    def test_posix_leaves_exec_bits_alone(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mihomo"
            f.write_bytes(b"x")
            f.chmod(0o755)
            with mock.patch.object(kernel, "MIHOMO", f), \
                 mock.patch.object(kernel, "IS_WINDOWS", False):
                kernel._ensure_executable()
            self.assertEqual(f.stat().st_mode & 0o777, 0o755)

    def test_windows_skips(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mihomo.exe"
            f.write_bytes(b"x")
            f.chmod(0o644)
            with mock.patch.object(kernel, "MIHOMO", f), \
                 mock.patch.object(kernel, "IS_WINDOWS", True):
                kernel._ensure_executable()
            self.assertFalse(f.stat().st_mode & 0o111)

    def test_missing_kernel_is_not_fatal(self):
        with mock.patch.object(kernel, "MIHOMO", Path(tempfile.gettempdir()) / "nope-xyz"), \
             mock.patch.object(kernel, "IS_WINDOWS", False):
            kernel._ensure_executable()  # 只警告


class DisguiseOffsetTest(unittest.TestCase):
    def test_utc_label_parsing(self):
        self.assertEqual(disguise._offset_from_utc_label("UTC+08:00"), 8.0)
        self.assertEqual(disguise._offset_from_utc_label("UTC-05:30"), -5.5)
        self.assertEqual(disguise._offset_from_utc_label("UTC+0"), 0.0)
        self.assertIsNone(disguise._offset_from_utc_label("Asia/Tokyo"))
        self.assertIsNone(disguise._offset_from_utc_label(""))

    def test_tz_id_follows_platform(self):
        pair = ("Tokyo Standard Time", "Asia/Tokyo")
        with mock.patch.object(disguise, "IS_WINDOWS", True):
            self.assertEqual(disguise._tz_id_for_platform(pair), "Tokyo Standard Time")
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            self.assertEqual(disguise._tz_id_for_platform(pair), "Asia/Tokyo")

    def test_posix_offset_from_iana(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            self.assertEqual(disguise._tz_offset_hours("Asia/Tokyo"), 9.0)
            self.assertEqual(disguise._tz_offset_hours("UTC-05:00"), -5.0)

    def test_posix_offset_unknown_zone_falls_back_to_local(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False), \
             mock.patch.object(disguise, "local_offset_hours", return_value=8.0):
            self.assertEqual(disguise._tz_offset_hours("Not/AZone"), 8.0)

    def test_empty_tz_is_unknown(self):
        self.assertIsNone(disguise._tz_offset_hours(""))


class DisguisePosixTest(unittest.TestCase):
    def test_posix_tz_id_prefers_env(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"}):
            self.assertEqual(disguise._posix_tz_id(), "Europe/Berlin")

    def test_posix_tz_id_ignores_leading_colon(self):
        with mock.patch.dict(os.environ, {"TZ": ":Asia/Tokyo"}):
            self.assertEqual(disguise._posix_tz_id(), "Asia/Tokyo")

    def test_posix_fingerprint_shape(self):
        with mock.patch.object(disguise, "_posix_tz_id", return_value="Asia/Tokyo"), \
             mock.patch.object(disguise, "_posix_cn_fonts", return_value=["Noto Sans CJK SC"]), \
             mock.patch.object(disguise, "local_offset_hours", return_value=9.0), \
             mock.patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "",
                                            "LANG": "en_US.UTF-8"}, clear=False):
            fp = disguise._read_fingerprint_posix()
        self.assertTrue(fp["ok"])
        self.assertEqual(fp["tz_id"], "Asia/Tokyo")
        self.assertEqual(fp["locale"], "en-US")
        self.assertEqual(fp["cn_fonts"], ["Noto Sans CJK SC"])
        self.assertNotIn("error", fp)

    def test_posix_fingerprint_marks_unknown(self):
        with mock.patch.object(disguise, "_posix_tz_id", return_value=""), \
             mock.patch.object(disguise, "_posix_cn_fonts", return_value=[]), \
             mock.patch.object(disguise, "local_offset_hours", return_value=None):
            fp = disguise._read_fingerprint_posix()
        self.assertFalse(fp["ok"])
        self.assertIn("error", fp)

    def test_score_works_on_posix(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            sc = disguise.score({"tz_id": "Asia/Tokyo", "locale": "en-US",
                                 "cn_fonts": []}, "US")
        self.assertTrue(sc["known"])
        self.assertEqual(sc["score"], 0)

    def test_posix_refuses_system_tz_change(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            ok, msg = disguise.set_timezone_for("US")
        self.assertFalse(ok)
        self.assertIn("这个系统上不改系统时区", msg)

    def test_posix_never_asks_for_admin(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            ok, _msg, need = disguise.set_timezone_for_ex("US")
        self.assertFalse(ok)
        self.assertFalse(need)

    def test_posix_launcher_is_shell_script(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(disguise, "IS_WINDOWS", False), \
             mock.patch.object(disguise, "LAUNCH_DIR", Path(d)):
            ok, path = disguise.make_launcher("JP", "claude", 17991)
            self.assertTrue(ok)
            p = Path(path)
            body = p.read_text(encoding="utf-8")
            self.assertEqual(p.suffix, ".sh")
            self.assertIn('export TZ="Asia/Tokyo"', body)
            self.assertIn("17991", body)
            self.assertIn('exec claude "$@"', body)
            # POSIX 上环境变量区分大小写：大写小写都得给
            self.assertIn('export https_proxy="http://127.0.0.1:17991"', body)
            self.assertIn('export all_proxy="http://127.0.0.1:17991"', body)
            self.assertIn('export no_proxy=', body)
            if os.name != "nt":  # Windows 的文件模式不表达可执行位
                self.assertTrue(p.stat().st_mode & 0o111)

    def test_launcher_rejects_unknown_tool(self):
        with mock.patch.object(disguise, "IS_WINDOWS", False):
            ok, msg = disguise.make_launcher("JP", "../evil", 17991)
        self.assertFalse(ok)
        self.assertIn("未知工具", msg)


class ImportSafetyTest(unittest.TestCase):
    def test_disguise_does_not_import_winreg_at_module_level(self):
        self.assertFalse(hasattr(disguise, "winreg"))
        src = Path(disguise.__file__).read_text(encoding="utf-8")
        self.assertNotIn("\nimport winreg\n", src)

    def test_popen_calls_never_hardcode_windows_flags(self):
        for mod in (kernel, disguise):
            src = Path(mod.__file__).read_text(encoding="utf-8")
            self.assertNotIn("creationflags=CREATE_NO_WINDOW |", src.replace(
                "creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP", ""))


if __name__ == "__main__":
    unittest.main()
