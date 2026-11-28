"""生成 assets/moor.ico —— 与界面左上的品牌标形状一致（两个圆点 + 虚线连接）。

不依赖 Pillow / cairosvg：按有符号距离场逐像素算覆盖率（自带抗锯齿），
再用 zlib 手写 PNG，最后拼成 PNG-in-ICO（Vista 起的合法写法）。

用法：python tools/make_icon.py
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZES = (256, 64, 48, 32, 16)
# 额外留几张给 macOS 的 .icns（iconutil 要 16/32/128/256/512/1024）
PNGS = (16, 32, 64, 128, 256, 512, 1024)

BG = (0x1D, 0x1D, 0x1F)      # 与界面 ink 同色
INK = (0xF5, 0xF5, 0xF7)     # 左点：实心
LINK = (0x86, 0x86, 0x8B)    # 中间虚线
ACCENT = (0x0A, 0x84, 0xFF)  # 右圆：品牌蓝

UNIT = 24.0                  # 品牌标自己的坐标系（viewBox 0 0 24 24）
CORNER = 5.4                 # 圆角半径，跟 macOS 图标比例接近


def _cover(d: float) -> float:
    """有符号距离 -> 覆盖率。d<0 在形状内部。"""
    return min(1.0, max(0.0, 0.5 - d))


def _squircle(px: float, py: float) -> float:
    h = UNIT / 2.0
    dx = abs(px - h) - (h - CORNER)
    dy = abs(py - h) - (h - CORNER)
    ox, oy = max(dx, 0.0), max(dy, 0.0)
    return _cover(math.hypot(ox, oy) + min(max(dx, dy), 0.0) - CORNER)


def _circle(px: float, py: float, cx: float, cy: float, r: float) -> float:
    return _cover(math.hypot(px - cx, py - cy) - r)


def _ring(px: float, py: float, cx: float, cy: float, r: float, w: float) -> float:
    return _cover(abs(math.hypot(px - cx, py - cy) - r) - w / 2.0)


def _dashes(px: float, py: float, x0: float, x1: float, y: float, w: float,
            on: float = 1.5, off: float = 2.1) -> float:
    if px < x0 - w or px > x1 + w:
        return 0.0
    t = (px - x0) % (on + off)
    if t > on:                       # 落在空隙里
        return 0.0
    return _cover(abs(py - y) - w / 2.0)


def _blend(dst, src, a: float):
    if a <= 0.0:
        return dst
    if a >= 1.0:
        return src
    return tuple(int(round(s * a + d * (1.0 - a))) for s, d in zip(src, dst))


def render(size: int) -> bytes:
    """返回 size×size 的 RGBA 原始像素（每行 RGBA）。"""
    rows = []
    step = UNIT / size
    for y in range(size):
        py = (y + 0.5) * step
        row = bytearray()
        for x in range(size):
            px = (x + 0.5) * step
            alpha = _squircle(px, py)
            px3 = BG
            px3 = _blend(px3, INK, _circle(px, py, 5.4, 12.0, 2.7))
            px3 = _blend(px3, LINK, _dashes(px, py, 9.2, 14.8, 12.0, 1.4))
            px3 = _blend(px3, ACCENT, _ring(px, py, 18.6, 12.0, 2.7, 1.7))
            row += bytes((px3[0], px3[1], px3[2], int(round(alpha * 255))))
        rows.append(bytes(row))
    return b"".join(rows)


def png(size: int) -> bytes:
    raw = render(size)
    stride = size * 4
    body = b"".join(b"\x00" + raw[i:i + stride] for i in range(0, len(raw), stride))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    head = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head)
            + chunk(b"IDAT", zlib.compress(body, 9)) + chunk(b"IEND", b""))


def ico(images: list[tuple[int, bytes]]) -> bytes:
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    blobs = b""
    for size, data in images:
        dim = 0 if size >= 256 else size      # 256 在字段里写 0
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    return out + blobs


def main() -> int:
    root = Path(__file__).resolve().parent.parent / "assets"
    root.mkdir(parents=True, exist_ok=True)
    images = [(s, png(s)) for s in SIZES]
    target = root / "moor.ico"
    target.write_bytes(ico(images))
    print("wrote", target, target.stat().st_size, "bytes")
    for s in PNGS:
        data = dict(images).get(s) or png(s)
        (root / f"moor-{s}.png").write_bytes(data)
        print("  png", s, len(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
