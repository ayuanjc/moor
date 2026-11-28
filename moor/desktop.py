"""原生窗口：把同一份 ui/ 装进系统自带的 WebView，而不是开一个浏览器标签。

为什么不重写成「真桌面界面」：界面已经是一份完整的单页应用（近千行），换成
Qt / WinForms 等于从头再写一遍，两份 bug 各修一次，还很难保持同步。WebView
窗口对用户来说就是普通窗口 —— 自己的任务栏按钮、自己的图标、自己的关闭按钮，
没有地址栏、没有标签页、没有「网页管理」的感觉。

后端（都由 pywebview 选）：
  Windows -> WebView2（系统自带，Win10/11 默认装了 Edge 就有）
  macOS   -> WKWebView（系统自带）
缺 pywebview、或者后端起不来，都退回浏览器（run.py 里那条老路），
不会因为这个模块而启动失败。
"""
from __future__ import annotations

import logging
import os
import threading

from . import paths

log = logging.getLogger("desktop")

TITLE = "Moor — 一个账号一个出口"
ICON = "moor.ico" if os.name == "nt" else "moor-256.png"
MIN_SIZE = (980, 660)
SIZE = (1180, 840)


def _import():
    """惰性 import：没装 pywebview 的机器上，这个模块 import 本身不能失败。"""
    try:
        import webview  # noqa: F401
        return webview
    except Exception as e:  # noqa: BLE001
        log.info("没有 pywebview，界面走浏览器：%s", e)
        return None


def available() -> bool:
    """能不能开原生窗口。MOOR_BROWSER=1 强制走浏览器（排查用）。"""
    if os.environ.get("MOOR_BROWSER"):
        return False
    return _import() is not None


class Window:
    """一个 WebView 窗口。open() 建窗口，run() 进 GUI 消息循环（必须主线程）。

    窗口一关就回调 on_closed —— run.py 拿它当退出信号，和托盘「退出 Moor」
    走同一条路。pywebview 的 start() 在所有窗口关掉后自己返回，所以主线程
    能干净地走到收尾。
    """

    def __init__(self, url: str, tip: str = TITLE, size=SIZE, min_size=MIN_SIZE,
                 on_closed=None) -> None:
        self.url = url
        self.tip = tip
        self.size = size
        self.min_size = min_size
        self.on_closed = on_closed
        self._wv = None
        self._win = None
        self._closed = False
        self._lock = threading.Lock()

    # ── 生命周期 ──────────────────────────────────────
    def open(self) -> bool:
        """建窗口。失败回 False，调用方退回浏览器。"""
        wv = _import()
        if wv is None:
            return False
        try:
            self._win = wv.create_window(
                self.tip, url=self.url,
                width=self.size[0], height=self.size[1], min_size=self.min_size,
                background_color="#f5f5f7",
                text_select=True, confirm_close=False,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("开不了原生窗口：%s", e)
            self._win = None
            return False
        try:
            self._win.events.closed += self._notify_closed
        except Exception as e:  # noqa: BLE001 - 老版本没有事件接口
            log.info("窗口事件接口不可用：%s", e)
        self._wv = wv
        log.info("原生窗口已就绪：%s", self.url)
        return True

    def run(self) -> None:
        """进 GUI 事件循环，窗口全关才返回。必须由主线程调用。"""
        wv = self._wv
        if wv is None:
            return
        kw = {"private_mode": False}      # 否则每次启动都清 localStorage：主题/语言记不住
        store = self._store()
        if store is not None:
            kw["storage_path"] = str(store)
        icon = self._icon()
        if icon is not None:
            kw["icon"] = icon             # 任务栏 / 标题栏用的品牌图标
        try:
            wv.start(**kw)
        except TypeError:
            # 老版本不认这两个参数：退回默认，功能不受影响（只是每次都重新记设置）
            wv.start()
        finally:
            self._wv = None

    def show(self) -> bool:
        """把窗口叫到前面来（第二次双击 Moor、托盘「打开界面」）。"""
        win = self._win
        if win is None:
            return False
        ok = False
        for name in ("show", "restore"):
            fn = getattr(win, name, None)
            if not callable(fn):
                continue
            try:
                fn()
                ok = True
            except Exception:  # noqa: BLE001
                pass
        try:                      # on_top 闪一下：Windows 上靠它把窗口顶到最前
            win.on_top = True
            win.on_top = False
        except Exception:  # noqa: BLE001
            pass
        return ok

    def close(self) -> None:
        """从任何线程关窗口。已经关了就是空操作。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        win = self._win
        if win is None:
            return
        try:
            win.destroy()
        except Exception as e:  # noqa: BLE001
            log.info("关窗口失败（可能已经关了）：%s", e)

    @property
    def closed(self) -> bool:
        return self._closed

    # ── 内部 ──────────────────────────────────────────
    def _store(self):
        """WebView 的持久化目录。放不进去就不传（e.g. .app 在只读位置上）。"""
        try:
            path = paths.DATA / "webview"
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".writable"
            probe.write_text("ok", encoding="ascii")
            probe.unlink()
            return path
        except OSError as e:
            log.info("WebView 数据目录不可写，用系统默认：%s", e)
            return None

    def _icon(self):
        """assets/ 里那张品牌图标。打包后会跟着 ui/ bin/ 一起拷到 exe 旁边。"""
        path = paths.ROOT / "assets" / ICON
        return str(path) if path.exists() else None

    def _notify_closed(self, *_args) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        cb = self.on_closed
        if cb is None:
            return
        try:
            cb()
        except Exception as e:  # noqa: BLE001
            log.warning("窗口关闭回调出错：%s", e)


__all__ = ["Window", "available", "TITLE", "SIZE", "MIN_SIZE"]
