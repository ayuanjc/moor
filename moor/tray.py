"""Windows 托盘图标 —— 无窗口模式下唯一的入口。

只用 ctypes 调 user32/shell32：不引 pystray、不引 Pillow。依赖越少，打包越小，
「为什么这软件看着可疑」的问题也越少。

托盘起不来不算错误：Tray.start() 回 False，程序按无托盘继续跑 —— 界面还能从
浏览器进，第二次双击会拉起已经在跑的那个实例，POST /api/quit 也能退出。
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
import webbrowser

from . import __version__, paths
from .menu import WM_DRAWITEM, WM_MEASUREITEM, TrayMenu

log = logging.getLogger("tray")

IS_WIN = sys.platform == "win32"

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_APP = 0x8000
WM_TRAY = WM_APP + 1        # Shell_NotifyIcon 的回调消息
WM_QUIT_APP = WM_APP + 2    # 自己人叫停

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04
NIF_INFO = 0x10
NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIIF_INFO = 0x1

ERROR_CLASS_ALREADY_EXISTS = 1410


def _cursor_pos() -> tuple[int, int]:
    """鼠标现在在哪（屏幕坐标）。非 Windows 回 (0, 0)。

    单独抽出来是为了不在 POSIX 上碰到 `wintypes`（那边根本没有这个模块），
    菜单的分发逻辑才能在没有 Windows 的机器上照样被测试覆盖。
    """
    if not IS_WIN:
        return (0, 0)
    from ctypes import wintypes as wt
    pts = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pts))
    return (int(pts.x), int(pts.y))

if IS_WIN:
    from ctypes import wintypes

    _WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT),
                    ("lpfnWndProc", _WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HANDLE),
                    ("hIcon", wintypes.HANDLE),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HANDLE),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR)]

    class NOTIFYICONDATAW(ctypes.Structure):
        """Vista 之后的完整布局。cbSize 必须正好等于 sizeof：
        少一个字段 Shell 就整条拒收，而它不告诉你为什么。"""

        _fields_ = [("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HANDLE),
                    ("szTip", wintypes.WCHAR * 128),
                    ("dwState", wintypes.DWORD),
                    ("dwStateMask", wintypes.DWORD),
                    ("szInfo", wintypes.WCHAR * 256),
                    ("uVersion", wintypes.UINT),
                    ("szInfoTitle", wintypes.WCHAR * 64),
                    ("dwInfoFlags", wintypes.DWORD),
                    ("guidItem", wintypes.BYTE * 16),
                    ("hBalloonIcon", wintypes.HANDLE)]

    def _configure():
        """句柄类参数必须标 argtypes/restype，否则 64 位下返回值会被截成 int。"""
        u = ctypes.WinDLL("user32", use_last_error=True)
        s = ctypes.WinDLL("shell32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)

        k.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        k.GetModuleHandleW.restype = wintypes.HANDLE

        u.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
        u.RegisterClassW.restype = wintypes.WORD
        u.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.HANDLE, wintypes.HANDLE, wintypes.LPVOID)
        u.CreateWindowExW.restype = wintypes.HWND
        u.DestroyWindow.argtypes = (wintypes.HWND,)
        u.DestroyWindow.restype = wintypes.BOOL
        u.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT,
                                   wintypes.WPARAM, wintypes.LPARAM)
        u.PostMessageW.restype = wintypes.BOOL
        u.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                  wintypes.UINT, wintypes.UINT)
        u.GetMessageW.restype = wintypes.BOOL
        u.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
        u.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
        u.DispatchMessageW.restype = ctypes.c_ssize_t
        u.PostQuitMessage.argtypes = (ctypes.c_int,)
        u.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
        u.RegisterWindowMessageW.restype = wintypes.UINT
        u.CreatePopupMenu.restype = wintypes.HANDLE
        u.AppendMenuW.argtypes = (wintypes.HANDLE, wintypes.UINT,
                                  ctypes.c_size_t, wintypes.LPCWSTR)
        u.AppendMenuW.restype = wintypes.BOOL
        u.DestroyMenu.argtypes = (wintypes.HANDLE,)
        u.DestroyMenu.restype = wintypes.BOOL
        u.TrackPopupMenu.argtypes = (wintypes.HANDLE, wintypes.UINT, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                     wintypes.LPVOID)
        u.TrackPopupMenu.restype = ctypes.c_int
        u.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        u.SetForegroundWindow.argtypes = (wintypes.HWND,)
        u.LoadIconW.argtypes = (wintypes.HANDLE, wintypes.LPVOID)
        u.LoadIconW.restype = wintypes.HANDLE

        s.Shell_NotifyIconW.argtypes = (wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
        s.Shell_NotifyIconW.restype = wintypes.BOOL
        s.ExtractIconExW.argtypes = (wintypes.LPCWSTR, ctypes.c_int,
                                     ctypes.POINTER(wintypes.HANDLE),
                                     ctypes.POINTER(wintypes.HANDLE), wintypes.UINT)
        s.ExtractIconExW.restype = wintypes.UINT
        return u, s, k

    USER32, SHELL32, KERNEL32 = _configure()


class Tray:
    """一个托盘图标 + 一个右键菜单 + 一个气泡通道。

    所有窗口操作都在自己的线程里：创建窗口的线程必须是跑消息循环的那个线程，
    否则 Windows 会把消息投进一个没人处理的队列。
    """

    ID_OPEN = 1
    ID_DIR = 2
    ID_QUIT = 3
    CLASS_NAME = "MoorTrayWindow"
    OPEN_DEBOUNCE_S = 0.8

    def __init__(self, url="", tip: str = "Moor", on_quit=None, on_open=None,
                 status=None) -> None:
        self.url = url                     # str 或 callable
        self.tip = tip
        self.on_quit = on_quit
        self.on_open = on_open             # 有原生窗口时优先叫它，其次才开浏览器
        self.status = status               # 菜单副标题：callable -> str
        self._menu_obj = None              # 正在显示的自绘菜单（绘制回调要找它）
        self._hwnd = 0
        self._nid = None
        self._icon = 0
        self._proc = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._closing = False
        self._ok = False
        self._last_open = 0.0              # 上次拉浏览器的时刻（去抖用）
        self._taskbar_msg = 0              # Explorer 重启时广播的消息号

    # ── 对外 ──────────────────────────────────────────
    @property
    def ok(self) -> bool:
        return self._ok

    def start(self, timeout: float = 4.0) -> bool:
        if not IS_WIN or os.environ.get("MOOR_NO_TRAY"):
            return False
        self._thread = threading.Thread(target=self._run, name="moor-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        if not self._ok:
            log.info("托盘点不起来，按无托盘运行")
        return self._ok

    def stop(self) -> None:
        """从任何线程叫停：只投一条消息，窗口与图标都在托盘线程里收拾。"""
        if not IS_WIN or not self._hwnd:
            return
        try:
            USER32.PostMessageW(self._hwnd, WM_QUIT_APP, 0, 0)
        except Exception as e:  # noqa: BLE001
            log.warning("叫停托盘失败：%s", e)

    def wait_closed(self, timeout: float = 4.0) -> bool:
        t = self._thread
        if t is None:
            return True
        t.join(timeout)
        return not t.is_alive()

    def open_ui(self) -> None:
        # 双击的原始消息序列是 DOWN / UP / DBLCLK，两个消息都会进来 —— 不去抖就
        # 一次双击开出两三个标签页。菜单项与双击共用同一道闸。
        now = time.monotonic()
        if now - self._last_open < self.OPEN_DEBOUNCE_S:
            return
        self._last_open = now
        if callable(self.on_open):
            try:
                if self.on_open():
                    return
            except Exception as e:  # noqa: BLE001
                log.warning("叫窗口失败，改开浏览器：%s", e)
        url = self.url() if callable(self.url) else self.url
        if not url:
            return
        try:
            webbrowser.open(str(url))
        except Exception as e:  # noqa: BLE001
            log.warning("打不开浏览器：%s", e)

    def open_data_dir(self) -> None:
        try:
            if IS_WIN:
                os.startfile(str(paths.DATA))  # type: ignore[attr-defined]
            else:
                webbrowser.open(paths.DATA.as_uri())
        except Exception as e:  # noqa: BLE001
            log.warning("打不开数据目录：%s", e)

    def notify(self, title: str, msg: str = "") -> bool:
        """气泡提示。托盘没起来就是 False —— 调用方不该因此改变行为。"""
        if not IS_WIN or not self._ok or self._nid is None:
            return False
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = str(title)[:63]
        nid.szInfo = str(msg)[:255]
        nid.dwInfoFlags = NIIF_INFO
        try:
            return bool(SHELL32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))
        except Exception as e:  # noqa: BLE001
            log.warning("气泡发不出去：%s", e)
            return False

    # ── 托盘线程 ──────────────────────────────────────
    def _run(self) -> None:
        try:
            if not self._create_window() or not self._add_icon():
                return
            self._ok = True
            self._ready.set()
            msg = wintypes.MSG()
            while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                USER32.TranslateMessage(ctypes.byref(msg))
                USER32.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:  # noqa: BLE001
            log.warning("托盘线程挂了：%s", e)
        finally:
            self._ok = False
            self._ready.set()
            self._remove_icon()
            if self._hwnd:
                try:
                    USER32.DestroyWindow(self._hwnd)
                except Exception:  # noqa: BLE001
                    pass
                self._hwnd = 0

    def _create_window(self) -> bool:
        hinst = KERNEL32.GetModuleHandleW(None)
        # 必须留住这个包装对象：WNDPROC 一旦被 GC，窗口过程就成了野指针
        self._proc = _WNDPROC(self._wndproc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = self.CLASS_NAME
        if not USER32.RegisterClassW(ctypes.byref(wc)):
            err = ctypes.get_last_error()
            if err != ERROR_CLASS_ALREADY_EXISTS:
                log.warning("注册托盘窗口类失败，错误码 %d", err)
                return False
        hwnd = USER32.CreateWindowExW(0, self.CLASS_NAME, self.CLASS_NAME, 0,
                                      0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            log.warning("建不出托盘窗口，错误码 %d", ctypes.get_last_error())
            return False
        self._hwnd = hwnd
        # Explorer 重启（崩溃/升级/手动重启）会把所有托盘图标清掉，Windows 随后
        # 广播 TaskbarCreated。不听这条消息，图标就永远回不来 —— 只能重启 Moor。
        try:
            self._taskbar_msg = int(USER32.RegisterWindowMessageW("TaskbarCreated") or 0)
        except Exception as e:  # noqa: BLE001
            log.warning("注册 TaskbarCreated 失败：%s", e)
            self._taskbar_msg = 0
        return True

    def _load_icon(self) -> int:
        """品牌图标优先，其次自己 exe 的图标，最后系统通用图标（只要不是 0 就行）。

        先读 assets/moor.ico，源码模式下托盘才不会显示 python 的图标；
        打包后 exe 图标本来就是蓝色的那个，但这层优先顺序仍然对。
        """
        try:
            from . import brand
            icon = brand.load_hicon(32)
            if icon:
                return icon
        except Exception as e:  # noqa: BLE001
            log.warning("读品牌图标失败，退回 exe 图标：%s", e)
        big = ctypes.c_void_p()
        small = ctypes.c_void_p()
        try:
            if SHELL32.ExtractIconExW(sys.executable, 0, ctypes.byref(big),
                                      ctypes.byref(small), 1):
                icon = small.value or big.value
                if icon:
                    return int(icon)
        except Exception:  # noqa: BLE001
            pass
        try:
            # IDI_APPLICATION = 32512，按 MAKEINTRESOURCE 的办法把整数当指针传
            return int(USER32.LoadIconW(None, ctypes.c_void_p(32512)) or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _add_icon(self) -> bool:
        self._icon = self._load_icon()
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self._icon
        nid.szTip = str(self.tip)[:127]
        if not SHELL32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            log.warning("托盘图标加不上去（通知区域被策略禁用？）")
            return False
        self._nid = nid
        return True

    def _remove_icon(self) -> None:
        nid = self._nid
        self._nid = None
        if nid is None:
            return
        try:
            SHELL32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception as e:  # noqa: BLE001
            log.warning("摘托盘图标失败：%s", e)

    def _rows(self):
        """菜单内容。自绘与回退共用这一份，改文案只改这里。"""
        return [("open", "打开界面", "window"),
                ("dir", "打开数据目录", "folder"),
                None,
                ("quit", "退出 Moor", "power")]

    def _subtitle(self) -> str:
        cb = self.status
        if not callable(cb):
            return str(self.tip or "")
        try:
            return str(cb() or "")
        except Exception as e:  # noqa: BLE001
            log.warning("取菜单副标题失败：%s", e)
            return ""

    def _menu(self) -> None:
        """右键菜单：自绘（moor/menu.py），画不出来就回退系统样式。"""
        menu = TrayMenu(self._rows(), title="Moor " + __version__, subtitle=self._subtitle())
        self._menu_obj = menu
        try:
            x, y = _cursor_pos()
            key = menu.show(self._hwnd, x, y)
        except Exception as e:  # noqa: BLE001
            log.warning("菜单出错：%s", e)
            key = ""
        finally:
            self._menu_obj = None
        if key == "open":
            self.open_ui()
        elif key == "dir":
            self.open_data_dir()
        elif key == "quit":
            self._close()

    def _menu_legacy(self) -> None:
        if not IS_WIN:
            return
        try:
            hmenu = USER32.CreatePopupMenu()
            USER32.AppendMenuW(hmenu, MF_STRING, self.ID_OPEN, "打开界面")
            USER32.AppendMenuW(hmenu, MF_STRING, self.ID_DIR, "打开数据目录")
            USER32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            USER32.AppendMenuW(hmenu, MF_STRING, self.ID_QUIT, "退出 Moor")
            pt = wintypes.POINT()
            USER32.GetCursorPos(ctypes.byref(pt))
            # 不先把窗口设成前台，菜单点到外面不会消失（文档里写着的坑）
            USER32.SetForegroundWindow(self._hwnd)
            cmd = USER32.TrackPopupMenu(
                hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x, pt.y, 0, self._hwnd, None)
            USER32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
            USER32.DestroyMenu(hmenu)
        except Exception as e:  # noqa: BLE001
            log.warning("托盘菜单出错：%s", e)
            return
        if cmd == self.ID_OPEN:
            self.open_ui()
        elif cmd == self.ID_DIR:
            self.open_data_dir()
        elif cmd == self.ID_QUIT:
            self._close()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_MEASUREITEM, WM_DRAWITEM):
            menu = self._menu_obj
            if menu is not None and menu.handle(msg, int(lparam or 0)):
                return 1
        if self._taskbar_msg and msg == self._taskbar_msg:
            # Explorer 换了新任务栏：图标没了，重新加一次（NIM_ADD 在这里是安全的，
            # 旧的一次随 explorer 一起消失了）。
            self._add_icon()
            return 0
        if msg == WM_TRAY:
            low = int(lparam) & 0xFFFF
            if low in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.open_ui()
            elif low in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._menu()
            return 0
        if msg in (WM_QUIT_APP, WM_CLOSE):
            self._close()
            return 0
        if msg == WM_DESTROY:
            USER32.PostQuitMessage(0)
            return 0
        return USER32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._remove_icon()
        if self._hwnd:
            USER32.DestroyWindow(self._hwnd)   # → WM_DESTROY → PostQuitMessage
        if self.on_quit:
            threading.Thread(target=self._call_quit, name="moor-quit", daemon=True).start()

    def _call_quit(self) -> None:
        try:
            self.on_quit()
        except Exception as e:  # noqa: BLE001
            log.warning("退出回调出错：%s", e)


__all__ = ["Tray", "IS_WIN"]
