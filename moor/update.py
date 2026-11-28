"""检查更新与自更新。

三条规矩：

1. 只发一个 GET 问 GitHub「最新 release 是什么」，再加一次下载；不传任何本机信息，
   没有账号、没有设备指纹，请求头只带 `Moor/<版本>`。
2. 网络失败一律当「不知道」：检查更新失败不该让任何功能变差，也不该弹窗打扰。
3. 能替换自己的只有 Windows 打包版 —— 覆盖 exe 必须等旧进程退出，所以交给一个
   `.bat` 在后台等；源码模式与 macOS / Linux 只把下载页打开，不假装能自更新
   （macOS 的 .app 被系统缓存住了，就地覆盖往往重启还是旧的）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from . import __version__, logger

log = logger.get("update")

API = "https://api.github.com/repos/ayuanjc/moor/releases/latest"
PAGE = "https://github.com/ayuanjc/moor/releases/latest"
UA = "Moor/" + __version__
IS_WIN = os.name == "nt"


def parse_version(text: Any) -> tuple[int, ...]:
    """把 `v0.3.2` / `0.3` / `v1.2.3-beta` 读成可比较的元组；读不出来回 ()。"""
    m = re.match(r"\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text or ""))
    if not m:
        return ()
    return tuple(int(g or 0) for g in m.groups())


def newer(latest: Any, current: Any = __version__) -> bool:
    """latest 严格高于 current 才算「有新版本」—— 一样高、更低、读不出来都不算。"""
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def platform_key(platform: str | None = None, machine: str = "") -> str:
    """本机该拿哪个包。名字就是 release 资产里的片段。"""
    platform = sys.platform if platform is None else platform
    if not machine:
        try:
            machine = os.uname().machine
        except AttributeError:
            machine = os.environ.get("PROCESSOR_ARCHITECTURE", "")
    machine = (machine or "").lower()
    if platform.startswith("win"):
        return "win64"
    if platform == "darwin":
        return "macos-arm64" if machine in ("arm64", "aarch64") else "macos-x64"
    return "linux"


def pick_asset(assets: Any, key: str) -> dict | None:
    """在资产列表里找这个平台的 zip。找不到回 None，绝不猜。"""
    want = {
        "win64": ("win64", "windows"),
        "macos-arm64": ("macos-arm64", "mac-arm64", "macos_arm64"),
        "macos-x64": ("macos-x64", "macos-intel", "macos-x86_64"),
        "linux": ("linux",),
    }.get(key, (key,))
    for a in assets or []:
        name = str((a or {}).get("name") or "")
        low = name.lower()
        if not low.endswith(".zip"):
            continue
        if any(w in low for w in want):
            return {"name": name, "size": int((a or {}).get("size") or 0),
                    "url": str((a or {}).get("browser_download_url") or (a or {}).get("url") or "")}
    return None


def _get(url: str, timeout: float) -> tuple[int, str]:
    import requests  # 惰性：没网/没装依赖时也不该在 import 阶段炸

    r = requests.get(url, timeout=timeout,
                     headers={"Accept": "application/vnd.github+json", "User-Agent": UA})
    return int(r.status_code), r.text


def check(current: Any = __version__, timeout: float = 6.0, fetch=None,
          key: str | None = None) -> dict:
    """问一次 GitHub。返回的字典本身就是 state 里 `update` 那一块的内容。"""
    fetch = fetch or _get
    key = key or platform_key()
    out: dict = {
        "ok": False, "current": str(current), "latest": "", "available": False,
        "page": PAGE, "notes": "", "published_at": "", "asset": None,
        "key": key, "error": "", "checked_at": int(time.time()),
    }
    try:
        code, text = fetch(API, timeout)
    except Exception as e:  # noqa: BLE001 —— 断网、DNS、证书、超时都走这里
        out["error"] = "连不上 GitHub：" + str(e)[:80]
        return out
    if code == 404:
        out["error"] = "仓库还没有发布过版本"
        return out
    if code == 403:
        out["error"] = "GitHub 限流了，过一会儿再试"
        return out
    if code != 200:
        out["error"] = "GitHub 回了 HTTP %d" % code
        return out
    try:
        data = json.loads(text)
    except ValueError:
        out["error"] = "GitHub 回的不是 JSON"
        return out
    tag = str(data.get("tag_name") or data.get("name") or "")
    out["latest"] = tag.lstrip("vV")
    out["page"] = str(data.get("html_url") or PAGE)
    out["notes"] = str(data.get("body") or "")
    out["published_at"] = str(data.get("published_at") or "")
    out["asset"] = pick_asset(data.get("assets"), key)
    out["available"] = newer(out["latest"], current)
    out["ok"] = True
    if out["available"] and not out["asset"]:
        # 有新版但这个平台没有包：不是错误，只是不能一键更新
        out["error"] = "这个版本没有 %s 的安装包" % key
    return out


def download(asset: dict, dest_dir: Any, timeout: float = 180.0) -> Path:
    """把 zip 流式下载到 dest_dir，先写 .part 再改名（断在半路不会留下半个包）。"""
    name = str((asset or {}).get("name") or "Moor.zip")
    url = str((asset or {}).get("url") or "")
    if not url:
        raise ValueError("没有下载地址")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    part = dest.with_name(dest.name + ".part")
    import requests

    with requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": UA}) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_content(65536):
                if chunk:
                    f.write(chunk)
    part.replace(dest)
    return dest


def can_self_update(frozen: bool | None = None, platform: str | None = None) -> bool:
    """只有 Windows 上、且是打包版（有 exe 可替换）才谈自动更新。"""
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    platform = sys.platform if platform is None else platform
    return frozen and platform.startswith("win")


def _win(path: Any) -> str:
    """给 bat 里的路径：Windows 只认反斜杠，POSIX 上拼出来的 "/" 要在这里换掉。"""
    return str(path).replace("/", "\\")


def install_script(zip_path: Any, target: Any) -> str:
    """等 Moor 退出 → 解压 → 覆盖 → 重新打开。**在 Moor 自己退出之后**才会跑。"""
    zip_path = Path(zip_path)
    target = Path(target)
    tmp = zip_path.parent / "_unpack"
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "rem 由 Moor 生成：等旧进程退出，再把新文件盖上去。中途失败就只留日志。",
        "timeout /t 2 /nobreak >nul",
        ":wait",
        'tasklist /fi "imagename eq Moor.exe" 2>nul | find /i "Moor.exe" >nul && (',
        "  timeout /t 1 /nobreak >nul",
        "  goto wait",
        ")",
        'powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath \'%s\' -DestinationPath \'%s\' -Force"'
        % (_win(zip_path), _win(tmp)),
        'powershell -NoProfile -ExecutionPolicy Bypass -Command "Copy-Item -Path \'%s\\*\' -Destination \'%s\' -Recurse -Force"'
        % (_win(tmp), _win(target)),
        'rmdir /s /q "%s" 2>nul' % _win(tmp),
        'start "" "%s"' % _win(target / "Moor.exe"),
        'del "%~f0"',
    ]
    return "\r\n".join(lines) + "\r\n"


def apply(zip_path: Any, target: Any, spawn=None, platform: str | None = None) -> tuple[bool, str]:
    """写一个更新脚本并把它放出去。返回 (能不能自动更, 给人看的一句话)。"""
    platform = sys.platform if platform is None else platform
    if not platform.startswith("win"):
        return False, "这个系统上不自动替换 —— 打开下载页手动覆盖更稳"
    bat = Path(zip_path).with_name("moor-update.bat")
    bat.write_text(install_script(zip_path, target), encoding="utf-8", newline="")
    run = spawn or (lambda cmd: subprocess.Popen(
        cmd, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | 0x08000000, close_fds=True))
    try:
        run(["cmd", "/c", str(bat)])
    except Exception as e:  # noqa: BLE001
        return False, "更新脚本没跑起来：" + str(e)[:80]
    return True, "更新包已就绪 —— 退出 Moor 后会自动替换并重新打开"


def open_page(url: str = PAGE) -> bool:
    try:
        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001
        return False


__all__ = ["API", "PAGE", "parse_version", "newer", "platform_key", "pick_asset",
           "check", "download", "can_self_update", "install_script", "apply", "open_page"]
