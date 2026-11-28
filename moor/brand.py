r"""品牌图标：窗口、任务栏、托盘都用 assets/ 里那一份，不再随便捡个系统图标。

Windows 上窗口图标默认取自 exe（源码模式下就是 python.exe 那个蓝底图标），
所以光给 webview 传 icon 是不够的：窗口一出现就得 WM_SETICON，任务栏和
Alt-Tab 才会显示 Moor 自己的图标。托盘同理，原来先 ExtractIconExW 拿 exe
图标，源码模式下会显示 python 的图标 —— 这里统一先读 assets/moor.ico。
"""

from __future__ import annotations

import ctypes
import logging
import os
import time

from . import paths

log = logging.getLogger(__name__)

IS_WIN = os.name == "nt"
ICON_ICO = "moor.ico"
ICON_PNG = "moor-256.png"

WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010

__all__ = ["IS_WIN", "icon_path", "load_hicon", "apply_window_icon"]


def icon_path() -> str:
    """assets/ 里的品牌图标；Windows 用 .ico（多尺寸），别处用 .png。"""
    want = ICON_ICO if IS_WIN else ICON_PNG
    other = ICON_PNG if IS_WIN else ICON_ICO
    for name in (want, other):
        path = paths.ROOT / "assets" / name
        if path.exists():
            return str(path)
    return ""


def load_hicon(size: int = 32, api=None) -> int:
    """把品牌图标读成 HICON。拿不到就回 0，调用方自己退回别的图标。"""
    if api is None and not IS_WIN:
        return 0
    path = icon_path()
    if not path:
        return 0
    try:
        api = api or _Win32()
        return int(api.load_image(path, int(size)) or 0)
    except Exception as e:  # noqa: BLE001
        log.warning("读不出品牌图标：%s", e)
        return 0


def apply_window_icon(title: str, timeout: float = 8.0, api=None) -> bool:
    """按标题找到窗口，把大/小图标都换成品牌图标。

    窗口要等 WebView 真正建出来才有 HWND，所以这里轮询而不是等某条消息；
    超时就放弃（图标不对不影响用，绝不能因此让界面起不来）。
    """
    if api is None and not IS_WIN:
        return False
    path = icon_path()
    if not path:
        return False
    try:
        api = api or _Win32()
        big = int(api.load_image(path, 32) or 0)
        small = int(api.load_image(path, 16) or 0)
        if not big and not small:
            return False
        deadline = time.time() + max(0.0, float(timeout))
        while True:
            for hwnd, text in api.windows():
                if text == title or (title and text.startswith(title)):
                    api.set_icon(hwnd, ICON_BIG, big)
                    api.set_icon(hwnd, ICON_SMALL, small or big)
                    log.info("已给窗口换上品牌图标：%s", text)
                    return True
            if time.time() >= deadline:
                log.info("没找到标题为 %r 的窗口，图标保持原样", title)
                return False
            time.sleep(0.15)
    except Exception as e:  # noqa: BLE001
        log.warning("换窗口图标失败：%s", e)
        return False


class _Win32:
    """真正调 user32 的那一层。单独成类，测试里换成假的就行。"""

    def __init__(self) -> None:
        self.u = ctypes.windll.user32

    def load_image(self, path: str, size: int) -> int:
        u = self.u
        u.LoadImageW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint)
        u.LoadImageW.restype = ctypes.c_void_p
        h = u.LoadImageW(None, path, IMAGE_ICON, int(size), int(size), LR_LOADFROMFILE)
        return int(h or 0)

    def windows(self) -> list:
        out = []
        u = self.u
        proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        buf = ctypes.create_unicode_buffer(512)

        def _cb(hwnd, _lparam):
            n = u.GetWindowTextW(hwnd, buf, 512)
            if n > 0:
                out.append((int(hwnd or 0), buf.value))
            return 1

        cb = proc_t(_cb)          # 必须留住引用，回调被 GC 就是野指针
        u.EnumWindows.argtypes = (proc_t, ctypes.c_void_p)
        u.EnumWindows.restype = ctypes.c_int
        u.EnumWindows(cb, None)
        return out

    def set_icon(self, hwnd: int, kind: int, hicon: int) -> None:
        u = self.u
        u.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint,
                                   ctypes.c_void_p, ctypes.c_void_p)
        u.SendMessageW.restype = ctypes.c_void_p
        u.SendMessageW(ctypes.c_void_p(int(hwnd)), WM_SETICON,
                       ctypes.c_void_p(int(kind)), ctypes.c_void_p(int(hicon)))

