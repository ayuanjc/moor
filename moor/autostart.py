r"""开机自启：只写当前用户的 Run 项。

为什么是 HKCU\...\Run，而不是「任务计划」或「服务」：

- 不需要管理员 —— 这是个解压即用的绿色软件，安装目录可以是任何地方；
- 用户能在「任务管理器 → 启动应用」里自己关掉，不用回来找这个软件；
- 出了问题最多是「开机不启动」，不会留下半启动的系统状态。

意图存在 settings（autostart），实际状态在注册表。两者天然会不一致：用户把 exe
挪了位置、手动删了注册表项、或者从设置页关掉但项还留着。所以这里只提供四个动作
（读 / 写 / 删 / 对账），由 App 启动时对一次账 —— 不在设置页里写「已开启」然后
实际什么都没发生。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from . import logger, paths

log = logger.get("autostart")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Moor"
# 自启时不弹浏览器：开机那一刻用户还在看桌面，弹一个窗口只会被关掉
QUIET = "--quiet"


def supported() -> bool:
    """注册表方案只在 Windows 上有意义。"""
    return os.name == "nt"


def launch_command() -> str:
    """开机自启该执行的命令行；取不到就返回空串，让调用方去报错。

    源码运行时用 pythonw.exe，否则每次开机都留一个黑窗口 —— 而这正是托盘
    那一版刚刚消灭掉的东西。
    """
    if getattr(sys, "frozen", False):  # PyInstaller
        return '"%s" %s' % (sys.executable, QUIET)
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.exists():
        exe = pyw
    script = paths.ROOT / "run.py"
    if not script.exists():
        return ""
    return '"%s" "%s" %s' % (exe, script, QUIET)


class Registry:
    """真注册表。只在 supported() 为真时构造。"""

    def __init__(self) -> None:
        import winreg

        self._w = winreg

    def read(self) -> str:
        w = self._w
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, RUN_KEY, 0, w.KEY_READ) as key:
                value, _kind = w.QueryValueEx(key, VALUE_NAME)
        except FileNotFoundError:
            return ""
        except OSError as e:
            log.warning("读开机自启项失败: %s", e)
            return ""
        return str(value or "")

    def write(self, command: str) -> tuple[bool, str]:
        w = self._w
        try:
            with w.CreateKeyEx(w.HKEY_CURRENT_USER, RUN_KEY, 0, w.KEY_SET_VALUE) as key:
                w.SetValueEx(key, VALUE_NAME, 0, w.REG_SZ, command)
        except OSError as e:
            return False, "写注册表失败：" + str(e)
        return True, ""

    def erase(self) -> tuple[bool, str]:
        w = self._w
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, RUN_KEY, 0, w.KEY_SET_VALUE) as key:
                w.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            return True, ""       # 本来就没有，也是「关着」
        except OSError as e:
            return False, "删开机自启项失败：" + str(e)
        return True, ""


_default: Any = None


def _backend(backend: Any = None) -> Any:
    """取一个后端。非 Windows 或 MOOR_NO_AUTOSTART=1 时返回 None。"""
    if backend is not None:
        return backend
    if not supported() or os.environ.get("MOOR_NO_AUTOSTART"):
        return None
    global _default
    if _default is None:
        try:
            _default = Registry()
        except Exception as e:  # noqa: BLE001 - winreg 缺失也不该炸掉整个界面
            log.warning("注册表不可用: %s", e)
            _default = False
    return _default or None


def read(backend: Any = None) -> str:
    b = _backend(backend)
    return "" if b is None else b.read()


def write(command: str, backend: Any = None) -> tuple[bool, str]:
    b = _backend(backend)
    if b is None:
        return False, "这个系统上不支持开机自启"
    if not command:
        return False, "命令行是空的"
    return b.write(command)


def erase(backend: Any = None) -> tuple[bool, str]:
    b = _backend(backend)
    if b is None:
        return False, "这个系统上不支持开机自启"
    return b.erase()


def sync(intent: bool, backend: Any = None) -> tuple[bool, str]:
    """按意图对账：开着就写成当前路径（exe 挪过也能修好），关着就删掉。"""
    b = _backend(backend)
    if b is None:
        # 关着且没有后端 = 无事可做；开着才算是失败
        return (True, "") if not intent else (False, "这个系统上不支持开机自启")
    if not intent:
        return erase(b) if read(b) else (True, "")
    command = launch_command()
    if not command:
        return False, "找不到可执行文件路径，没法设开机自启"
    if read(b) == command:
        return True, ""
    return write(command, b)


def state(intent: bool, backend: Any = None) -> dict:
    """给界面看的实况：意图、注册表里到底是什么、两者是否已经不一致。"""
    live = launch_command()
    enabled = read(backend)
    return {
        "supported": _backend(backend) is not None,
        "intent": bool(intent),
        "enabled": bool(enabled),
        "command": enabled,
        "expected": live,
        # 意图开着但没有项 / 有项但路径还是旧的（exe 被挪过）= 该修
        "drift": (bool(intent) != bool(enabled)) or (bool(enabled) and enabled != live),
    }


__all__ = ["RUN_KEY", "VALUE_NAME", "QUIET", "Registry", "supported",
           "launch_command", "read", "write", "erase", "sync", "state"]
