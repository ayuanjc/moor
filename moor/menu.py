"""托盘右键菜单 —— 自己画，因为系统默认那个又小又挤，跟界面不是一个东西。

只改观感，不改行为：行高够、左边有图标、悬停是圆角高亮、颜色跟系统明暗走。
全部走 GDI，不引任何库；画不出来（老系统缺字型/被安全软件拦）时回退到
系统默认菜单，托盘本身照常可用。
"""
from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger("menu")

IS_WIN = sys.platform == "win32"

WM_MEASUREITEM = 0x002C
WM_DRAWITEM = 0x002B

MF_OWNERDRAW = 0x0100
MF_SEPARATOR = 0x0800

ODS_SELECTED = 0x0001
ODS_DISABLED = 0x0004

DT_LEFT = 0x0000
DT_CENTER = 0x0001
DT_VCENTER = 0x0004
DT_SINGLELINE = 0x0020
DT_NOPREFIX = 0x0800
DT_END_ELLIPSIS = 0x8000
DT_HIDEPREFIX = 0x00100000

TRANSPARENT = 1
PS_SOLID = 0
PS_NULL = 5
NULL_BRUSH = 5
FW_NORMAL = 400
FW_SEMIBOLD = 600
CLEARTYPE_QUALITY = 5
DEFAULT_CHARSET = 1

# 版面（96 dpi 下的像素；其它缩放按比例放）
WIDTH = 236
ROW_H = 34
SEP_H = 11
HEAD_H = 50
PAD = 12
ICON_W = 18

LIGHT = {
    "bg": 0x00FDFDFD,       # 注意 GDI 是 0x00BBGGRR
    "ink": 0x001D1D1F,
    "ink2": 0x006A6A70,
    "hover": 0x00F3E7DA,    # accent 10% 铺在浅底上（BGR）
    "line": 0x00E6E6E8,
}
DARK = {
    "bg": 0x00262627,
    "ink": 0x00F5F5F2,
    "ink2": 0x00A0A0A1,
    "hover": 0x00483A2E,
    "line": 0x00353536,
}

if IS_WIN:
    from ctypes import wintypes

    class MEASUREITEMSTRUCT(ctypes.Structure):
        _fields_ = [("CtlType", wintypes.UINT),
                    ("CtlID", wintypes.UINT),
                    ("itemID", wintypes.UINT),
                    ("itemWidth", wintypes.UINT),
                    ("itemHeight", wintypes.UINT),
                    ("itemData", ctypes.c_size_t)]

    class DRAWITEMSTRUCT(ctypes.Structure):
        _fields_ = [("CtlType", wintypes.UINT),
                    ("CtlID", wintypes.UINT),
                    ("itemID", wintypes.UINT),
                    ("itemAction", wintypes.UINT),
                    ("itemState", wintypes.UINT),
                    ("hwndItem", wintypes.HANDLE),
                    ("hDC", wintypes.HANDLE),
                    ("rcItem", wintypes.RECT),
                    ("itemData", ctypes.c_size_t)]

    def _configure():
        u = ctypes.WinDLL("user32", use_last_error=True)
        g = ctypes.WinDLL("gdi32", use_last_error=True)
        u.CreatePopupMenu.restype = wintypes.HANDLE
        u.AppendMenuW.argtypes = (wintypes.HANDLE, wintypes.UINT,
                                  ctypes.c_size_t, wintypes.LPCWSTR)
        u.AppendMenuW.restype = wintypes.BOOL
        u.DestroyMenu.argtypes = (wintypes.HANDLE,)
        u.DestroyMenu.restype = wintypes.BOOL
        u.TrackPopupMenu.argtypes = (wintypes.HANDLE, wintypes.UINT, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                     ctypes.c_void_p)
        u.TrackPopupMenu.restype = ctypes.c_int
        u.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        u.SetForegroundWindow.argtypes = (wintypes.HWND,)
        u.GetDpiForWindow.argtypes = (wintypes.HWND,)
        u.GetDpiForWindow.restype = wintypes.UINT
        u.DrawTextW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_int,
                                ctypes.POINTER(wintypes.RECT), wintypes.UINT)
        u.DrawTextW.restype = ctypes.c_int
        g.CreateSolidBrush.argtypes = (wintypes.DWORD,)
        g.CreateSolidBrush.restype = wintypes.HANDLE
        g.CreatePen.argtypes = (ctypes.c_int, ctypes.c_int, wintypes.DWORD)
        g.CreatePen.restype = wintypes.HANDLE
        g.CreateFontW.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.LPCWSTR)
        g.CreateFontW.restype = wintypes.HANDLE
        g.SelectObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        g.SelectObject.restype = wintypes.HANDLE
        g.DeleteObject.argtypes = (wintypes.HANDLE,)
        g.DeleteObject.restype = wintypes.BOOL
        g.RoundRect.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
        g.RoundRect.restype = wintypes.BOOL
        u.FillRect.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.RECT),
                               wintypes.HANDLE)
        u.FillRect.restype = ctypes.c_int
        g.SetBkMode.argtypes = (wintypes.HANDLE, ctypes.c_int)
        g.SetBkMode.restype = ctypes.c_int
        g.SetTextColor.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        g.SetTextColor.restype = wintypes.DWORD
        g.MoveToEx.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
        g.LineTo.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_int)
        g.Arc.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          ctypes.c_int)
        g.Polygon.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.POINT),
                              ctypes.c_int)
        g.GetStockObject.argtypes = (ctypes.c_int,)
        g.GetStockObject.restype = wintypes.HANDLE
        return u, g

    USER32, GDI32 = _configure()


def _dark() -> bool:
    """系统当前是不是深色主题。读不到就当浅色。"""
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        try:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        finally:
            key.Close()
        return int(value) == 0
    except Exception:  # noqa: BLE001
        return False


class TrayMenu:
    """一次右键菜单：建表 → TrackPopupMenu → 收回被点的行。

    rows 是 [(key, 文字, 图标种类)]，None 表示分隔线；第一行是标题行（不可点）。
    所有 GDI 对象都在 _show 的作用域里建、在 finally 里删。
    """

    def __init__(self, rows, title: str = "Moor", subtitle: str = "") -> None:
        self.rows = rows
        self.title = title
        self.subtitle = subtitle
        self._scale = 1.0
        self._colors = DARK if _dark() else LIGHT

    # ── 版面 ──────────────────────────────────────────
    def _font_px(self, base: int) -> int:
        return int(round(base * self._scale))

    def _height(self, index: int) -> int:
        row = self._row(index)
        if row is None:
            return self._font_px(SEP_H)
        if row == "head":
            return self._font_px(HEAD_H)
        return self._font_px(ROW_H)

    def _row(self, index: int):
        """按菜单项序号取行；第 0 项是标题行。"""
        if index == 0:
            return "head"
        try:
            return self.rows[index - 1]
        except IndexError:
            return None

    # ── 对外 ──────────────────────────────────────────
    def show(self, hwnd, x: int = 0, y: int = 0) -> str:
        """弹出菜单，返回被点的行的 key；点了标题/外面回空串。"""
        if not IS_WIN:
            return ""
        try:
            return self._show(hwnd, x, y)
        except Exception as e:  # noqa: BLE001
            log.warning("自绘菜单出错，回退系统菜单：%s", e)
            return self._show_plain(hwnd, x, y)

    def handle(self, msg: int, lparam: int) -> bool:
        """WM_MEASUREITEM / WM_DRAWITEM。返回 True 表示这条消息归我们。"""
        if not IS_WIN:
            return False
        try:
            if msg == WM_MEASUREITEM:
                self._measure(ctypes.cast(lparam, ctypes.POINTER(MEASUREITEMSTRUCT)).contents)
                return True
            if msg == WM_DRAWITEM:
                self._draw(ctypes.cast(lparam, ctypes.POINTER(DRAWITEMSTRUCT)).contents)
                return True
        except Exception as e:  # noqa: BLE001
            log.warning("菜单绘制失败：%s", e)
            return True
        return False

    # ── 内部 ──────────────────────────────────────────
    def _ids(self):
        """每行一个命令 id：1..N（标题行 0，不可点）。"""
        return list(range(1, len(self.rows) + 1))

    def _show(self, hwnd, x: int, y: int) -> str:
        scale = 1.0
        try:
            dpi = int(USER32.GetDpiForWindow(hwnd) or 96)
            scale = max(1.0, dpi / 96.0)
        except Exception:  # noqa: BLE001
            scale = 1.0
        self._scale = scale

        hmenu = USER32.CreatePopupMenu()
        try:
            USER32.AppendMenuW(hmenu, MF_OWNERDRAW, 0, None)   # 标题行，id 0
            for i in self._ids():
                USER32.AppendMenuW(hmenu, MF_OWNERDRAW, i, None)
            pt = wintypes.POINT()
            if not x and not y:
                USER32.GetCursorPos(ctypes.byref(pt))
                x, y = pt.x, pt.y
            USER32.SetForegroundWindow(hwnd)
            cmd = USER32.TrackPopupMenu(
                hmenu, 0x0002 | 0x0080 | 0x0100,   # RIGHTBUTTON|NONOTIFY|RETURNCMD
                x, y, 0, hwnd, None)
        finally:
            USER32.DestroyMenu(hmenu)
        try:
            USER32.PostMessageW(hwnd, 0x0000, 0, 0)      # WM_NULL：让菜单彻底消失
        except Exception:  # noqa: BLE001
            pass
        if 1 <= int(cmd) <= len(self.rows):
            row = self.rows[int(cmd) - 1]
            if isinstance(row, tuple) and row:
                return str(row[0])
        return ""

    def _show_plain(self, hwnd, x: int, y: int) -> str:
        """回退：系统默认样式的菜单，功能一样，只是不好看。"""
        hmenu = USER32.CreatePopupMenu()
        try:
            for i, row in enumerate(self.rows, start=1):
                if row is None:
                    USER32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                else:
                    USER32.AppendMenuW(hmenu, 0, i, str(row[1]))
            pt = wintypes.POINT()
            if not x and not y:
                USER32.GetCursorPos(ctypes.byref(pt))
                x, y = pt.x, pt.y
            USER32.SetForegroundWindow(hwnd)
            cmd = USER32.TrackPopupMenu(hmenu, 0x0002 | 0x0080 | 0x0100, x, y, 0, hwnd, None)
        finally:
            USER32.DestroyMenu(hmenu)
        if 1 <= int(cmd) <= len(self.rows):
            row = self.rows[int(cmd) - 1]
            if isinstance(row, tuple) and row:
                return str(row[0])
        return ""

    def _measure(self, mis) -> None:
        mis.itemWidth = self._font_px(WIDTH)
        mis.itemHeight = self._height(int(mis.itemID))

    def _draw(self, dis) -> None:
        index = int(dis.itemID)
        row = self._row(index)
        hdc = dis.hDC
        rc = dis.rcItem
        c = self._colors
        selected = bool(dis.itemState & ODS_SELECTED)

        # 底色：整行先铺菜单底，选中行再叠一个圆角高亮
        self._fill(hdc, rc, c["bg"])
        if row is not None and row != "head" and selected:
            self._round(hdc, rc.left + 4, rc.top + 2, rc.right - 4, rc.bottom - 2,
                        self._font_px(8), c["hover"])

        if row == "head":
            self._text(hdc, self.title, rc.left + self._font_px(PAD), rc.top + self._font_px(9),
                       c["ink"], self._font_px(14), FW_SEMIBOLD, width=rc.right - rc.left - 2 * self._font_px(PAD))
            if self.subtitle:
                self._text(hdc, self.subtitle, rc.left + self._font_px(PAD),
                           rc.top + self._font_px(28), c["ink2"], self._font_px(11), FW_NORMAL,
                           width=rc.right - rc.left - 2 * self._font_px(PAD))
            return
        if row is None:                      # 分隔线：一条 1px 的浅线，左右留白
            y = (rc.top + rc.bottom) // 2
            self._fill(hdc, wintypes.RECT(rc.left + self._font_px(PAD), y,
                                          rc.right - self._font_px(PAD), y + 1), c["line"])
            return

        key, label, kind = (list(row) + [""])[:3]
        ink = c["ink"]
        icon_ink = c["ink"] if selected else c["ink2"]
        box = self._font_px(ICON_W)
        cx = rc.left + self._font_px(PAD) + box // 2
        cy = (rc.top + rc.bottom) // 2
        self._icon(hdc, str(kind or ""), cx, cy, self._font_px(7), icon_ink)
        self._text(hdc, str(label), rc.left + self._font_px(PAD + ICON_W + 8),
                   cy - self._font_px(10), ink, self._font_px(13), FW_NORMAL,
                   width=rc.right - rc.left - self._font_px(PAD + ICON_W + 16))

    # ── GDI 小工具 ────────────────────────────────────
    def _fill(self, hdc, rect, color: int) -> None:
        brush = GDI32.CreateSolidBrush(color)
        try:
            USER32.FillRect(hdc, ctypes.byref(rect), brush)
        finally:
            GDI32.DeleteObject(brush)

    def _round(self, hdc, left, top, right, bottom, radius: int, color: int) -> None:
        brush = GDI32.CreateSolidBrush(color)
        pen = GDI32.CreatePen(PS_SOLID, 1, color)
        old_b = GDI32.SelectObject(hdc, brush)
        old_p = GDI32.SelectObject(hdc, pen)
        try:
            GDI32.RoundRect(hdc, left, top, right, bottom, radius * 2, radius * 2)
        finally:
            GDI32.SelectObject(hdc, old_b)
            GDI32.SelectObject(hdc, old_p)
            GDI32.DeleteObject(brush)
            GDI32.DeleteObject(pen)

    def _font(self, px: int, weight: int = FW_NORMAL):
        return GDI32.CreateFontW(-px, 0, 0, 0, weight, 0, 0, 0, DEFAULT_CHARSET,
                                 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")

    def _text(self, hdc, text: str, x: int, y: int, color: int, px: int,
              weight: int = FW_NORMAL, width: int = 0) -> None:
        font = self._font(px, weight)
        old = GDI32.SelectObject(hdc, font)
        GDI32.SetBkMode(hdc, TRANSPARENT)
        GDI32.SetTextColor(hdc, color)
        rect = wintypes.RECT(x, y, x + (width or self._font_px(WIDTH)), y + px + self._font_px(6))
        try:
            USER32.DrawTextW(hdc, text, -1, ctypes.byref(rect),
                             DT_LEFT | DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX | DT_END_ELLIPSIS)
        finally:
            GDI32.SelectObject(hdc, old)
            GDI32.DeleteObject(font)

    def _icon(self, hdc, kind: str, cx: int, cy: int, half: int, color: int) -> None:
        """三种图标都用线条画：窗口、文件夹、电源。缺字型的机器上也不会出现方框。"""
        pen = GDI32.CreatePen(PS_SOLID, max(1, int(round(self._scale * 1.4))), color)
        brush = GDI32.CreateSolidBrush(color)
        old_p = GDI32.SelectObject(hdc, pen)
        try:
            if kind == "window":
                GDI32.SelectObject(hdc, GDI32.GetStockObject(NULL_BRUSH))
                GDI32.RoundRect(hdc, cx - half, cy - half + 1, cx + half, cy + half - 1, 3, 3)
                GDI32.MoveToEx(hdc, cx - half, cy - half + 4, None)
                GDI32.LineTo(hdc, cx + half, cy - half + 4)
            elif kind == "folder":
                GDI32.SelectObject(hdc, brush)
                top = cy - half + 2
                GDI32.RoundRect(hdc, cx - half, top + 3, cx + half, cy + half - 1, 3, 3)
                GDI32.RoundRect(hdc, cx - half, top, cx - half + half, top + 4, 2, 2)
            elif kind == "power":
                GDI32.SelectObject(hdc, GDI32.GetStockObject(NULL_BRUSH))
                GDI32.Arc(hdc, cx - half, cy - half + 1, cx + half, cy + half - 1,
                          cx + half, cy, cx - half, cy)
                GDI32.MoveToEx(hdc, cx, cy - half, None)
                GDI32.LineTo(hdc, cx, cy + 1)
        finally:
            GDI32.SelectObject(hdc, old_p)
            GDI32.DeleteObject(pen)
            GDI32.DeleteObject(brush)


__all__ = ["TrayMenu", "IS_WIN", "WM_DRAWITEM", "WM_MEASUREITEM"]
