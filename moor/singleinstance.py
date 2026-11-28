"""单实例：同一份 data 同时只允许一个 Moor 进程。

两个内核跑同一个订阅，机场会按「同时在线设备数」软拒绝，结果是两边都拿不到
节点——所以第二次启动不是「再开一个窗口」，而是把已经在跑的那个界面叫出来。

两条实现，都不用第三方库：
- Windows：命名互斥体（内核对象）。进程崩了由系统回收，不会留下僵尸锁。
- 其它平台：app.lock 上的 flock（paths.LOCK_FILE 早就定义了，一直没人用）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import urllib.request

from . import paths

log = logging.getLogger("instance")

_ERROR_ALREADY_EXISTS = 183


def default_name() -> str:
    """名字跟着数据目录走：绿色版拷两份、各用各的 data，应该能同时开。"""
    digest = hashlib.sha1(str(paths.DATA).lower().encode("utf-8")).hexdigest()[:12]
    return "Moor-" + digest


class Instance:
    """拿到就 held=True；拿不到说明已经有实例在跑。"""

    def __init__(self, name: str = "") -> None:
        self.name = name or default_name()
        self._handle = None
        self._file = None

    @property
    def held(self) -> bool:
        return self._handle is not None or self._file is not None

    def acquire(self) -> bool:
        if self.held:
            return True
        try:
            return self._acquire_win() if sys.platform == "win32" else self._acquire_posix()
        except Exception as e:  # noqa: BLE001
            # 加锁机制本身出问题（权限、沙箱）不该变成「双击没反应」：
            # 记一笔当没锁住，让程序照常起 —— 宁可偶尔多开，也不要根本开不了
            log.warning("单实例锁不可用（%s），按无锁继续", e)
            return True

    # ── Windows：命名互斥体 ────────────────────────────
    def _acquire_win(self) -> bool:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        k32.CloseHandle.restype = wintypes.BOOL

        # Local\ 前缀 = 只在当前登录会话可见：不需要管理员权限，跨会话也不会串
        handle = k32.CreateMutexW(None, False, "Local\\" + self.name)
        err = ctypes.get_last_error()
        if not handle:
            raise OSError("CreateMutexW 失败，错误码 %d" % err)
        if err == _ERROR_ALREADY_EXISTS:
            k32.CloseHandle(handle)   # 名字已被别人持有，这份句柄没用
            return False
        self._handle = handle
        return True

    # ── 其它平台：文件锁 ──────────────────────────────
    def _acquire_posix(self) -> bool:
        import fcntl

        paths.ensure_dirs()
        f = open(paths.LOCK_FILE, "a+", encoding="utf-8")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        try:
            f.seek(0)
            f.truncate()
            f.write(str(os.getpid()))
            f.flush()
        except OSError:
            pass
        self._file = f
        return True

    def release(self) -> None:
        if self._handle is not None:
            try:
                import ctypes
                from ctypes import wintypes

                k32 = ctypes.WinDLL("kernel32")
                k32.CloseHandle.argtypes = (wintypes.HANDLE,)
                k32.CloseHandle.restype = wintypes.BOOL
                k32.CloseHandle(self._handle)
            except Exception as e:  # noqa: BLE001
                log.warning("释放互斥体失败：%s", e)
            self._handle = None
        if self._file is not None:
            try:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
            except Exception:  # noqa: BLE001
                pass
            try:
                self._file.close()
            except Exception:  # noqa: BLE001
                pass
            self._file = None


def _settings_port() -> int:
    try:
        from .settings import Settings, port_setting

        return port_setting(Settings(), "ui_port", 7911)
    except Exception:  # noqa: BLE001
        return 7911


def browser_url(port: int = 0, timeout: float = 0.8) -> str:
    """已经在跑的那个 Moor 的界面地址；没有就回空串。

    只认「回的是 Moor 的 state」：端口是固定值，机器上别的软件也可能占着它，
    见 200 就拉浏览器会把用户送到别人的页面上。
    """
    try:
        port = int(port or _settings_port())
    except (TypeError, ValueError):
        return ""
    if not 1 <= port <= 65535:
        return ""
    base = "http://127.0.0.1:%d/" % port
    # 显式空 ProxyHandler：HTTP_PROXY 会把发往 127.0.0.1 的请求也带走，探测就永远失败
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "api/state", timeout=timeout) as resp:
            raw = resp.read(65536)
    except Exception:  # noqa: BLE001
        return ""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return ""
    state = data.get("state") if isinstance(data, dict) else None
    if isinstance(state, dict) and state.get("version"):
        return base
    return ""


def focus_ui(url: str = "", timeout: float = 1.5) -> bool:
    """请已经在跑的那个 Moor 把自己的窗口叫到前面。它没有原生窗口就回 False。"""
    if not url:
        return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url.rstrip("/") + "/api/focus", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read(4096).decode("utf-8", "replace") or "{}")
    except Exception:  # noqa: BLE001
        return False
    return bool(isinstance(data, dict) and data.get("shown"))


def focus_existing() -> str:
    """第二次启动时调用：把已经在跑的那个界面叫出来，返回它的地址。

    原生窗口模式优先让它自己 show（浏览器里再开一个标签是重复的界面）；
    叫不动（没窗口 / 老版本）才退回开浏览器。
    """
    import webbrowser

    url = browser_url()
    if not url:
        return ""
    if focus_ui(url):
        log.info("已把在跑的窗口叫到前面")
        return url
    try:
        webbrowser.open(url)
    except Exception as e:  # noqa: BLE001
        log.warning("打不开浏览器：%s", e)
    return url


__all__ = ["Instance", "default_name", "browser_url", "focus_ui", "focus_existing"]
