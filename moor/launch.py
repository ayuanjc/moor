"""把一个账号的端口接到浏览器 / 命令行工具上。

为什么单独一个模块：这件事和「系泊」是两回事 —— 锁好出口只是配置侧就绪，
真正让流量走这个端口的是浏览器参数或环境变量。新手卡在最后一步，卡的就是这里。

三条约定：
- 生成的脚本放在 data/launchers/，删掉就干净，不碰系统设置、不改系统代理。
- 浏览器用独立 --user-data-dir：同一个账号一个窗口一份 cookie，退出即结束，
  绝不和日常浏览器共用配置目录（否则登录态会串）。
- 命令行工具只影响这一次会话：脚本里 export 环境变量，不做永久修改。
"""
from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from . import paths
from .disguise import CC_TZ, TEMPLATE, TEMPLATE_SH

log = logging.getLogger("launch")

IS_WINDOWS = os.name == "nt"
LAUNCH_DIR = paths.DATA / "launchers"
BROWSER_DIR = paths.DATA / "browser"

#: 常见安装位置。找到哪个用哪个，找不到就让界面说清楚「没装 Chromium 系浏览器」。
WIN_BROWSERS = (
    ("Chrome", "Google/Chrome/Application/chrome.exe", ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")),
    ("Edge", "Microsoft/Edge/Application/msedge.exe", ("PROGRAMFILES", "PROGRAMFILES(X86)")),
)
MAC_BROWSERS = (
    ("Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ("Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
)
LINUX_BROWSERS = (
    ("Chrome", "/usr/bin/google-chrome"),
    ("Chromium", "/usr/bin/chromium"),
    ("Edge", "/usr/bin/microsoft-edge"),
)


def slug(text: str) -> str:
    """文件名用的短名：只留字母数字与汉字，其余折成连字符。"""
    out = []
    for ch in str(text or ""):
        if ch.isalnum() or ch == "-":
            out.append(ch)
        elif ch in " \t_/\\":
            out.append("-")
    name = "".join(out).strip("-")
    return name[:40] or "account"


def _candidates(platform: str | None, env: dict[str, str]) -> list[tuple[str, str]]:
    """按平台列出候选浏览器（kind, 可执行文件路径）。"""
    platform = (platform or sys.platform or "").lower()
    found: list[tuple[str, str]] = []
    if platform.startswith("win"):
        for kind, rel, roots in WIN_BROWSERS:
            for root in roots:
                base = env.get(root) or ""
                if base:
                    found.append((kind, str(Path(base) / rel)))
    elif platform == "darwin":
        found.extend(MAC_BROWSERS)
    else:
        found.extend(LINUX_BROWSERS)
    return found


def find_browser(platform: str | None = None, exists: Callable[[str], bool] | None = None,
                 env: dict[str, str] | None = None) -> tuple[str, str]:
    """返回 (名字, 可执行文件)。找不到就是 ("", "")，不猜。"""
    env = os.environ if env is None else env
    # 记者的 override：想用 Brave / Vivaldi 之类的，指一个路径就行
    override = str(env.get("MOOR_BROWSER_PATH") or "").strip()
    if override:
        exists = exists or (lambda p: Path(p).exists())
        return ("自定义", override) if exists(override) else ("", "")
    exists = exists or (lambda p: Path(p).exists())
    for kind, path in _candidates(platform, env):
        if exists(path):
            return kind, path
    return "", ""


def browser_profile_dir(name: str) -> Path:
    """一个账号一份浏览器配置目录（cookie 不串）。"""
    return BROWSER_DIR / slug(name)


def browser_args(port: int, profile_dir: Any) -> list[str]:
    """Chrome / Edge 的启动参数：只让这个实例走某个本地端口。"""
    port = int(port or 0)
    return [
        f"--proxy-server=http://127.0.0.1:{port}",
        f"--proxy-bypass-list=<-loopback>",   # 回环也不直连，否则本地服务逃出代理
        f"--user-data-dir={Path(profile_dir)}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
    ]


def browser_script(kind: str, exe: str, port: int, profile_dir: Any) -> Path:
    """写一个双击就开的脚本（Windows: .cmd，其它: .sh）。"""
    LAUNCH_DIR.mkdir(parents=True, exist_ok=True)
    args = browser_args(port, profile_dir)
    if IS_WINDOWS:
        path = LAUNCH_DIR / ("browser-" + slug(Path(profile_dir).name) + ".cmd")
        body = "@echo off\r\nchcp 65001 >nul\r\nrem 由 Moor 生成：这个窗口只走 127.0.0.1:%d，配置目录独立\r\n" % int(port or 0)
        body += 'start "" "%s" %s\r\n' % (exe, " ".join('"%s"' % a if " " in a else a for a in args))
    else:
        path = LAUNCH_DIR / ("browser-" + slug(Path(profile_dir).name) + ".sh")
        body = "#!/bin/sh\n# 由 Moor 生成：这个窗口只走 127.0.0.1:%d，配置目录独立\nexec %s %s \"$@\"\n" % (
            int(port or 0), shlex.quote(exe), " ".join(shlex.quote(a) for a in args))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body.encode("utf-8"))
    if not IS_WINDOWS:
        tmp.chmod(0o755)
    tmp.replace(path)
    return path


def tool_script(tool: str, cc: str, port: int, name: str = "") -> tuple[bool, str]:
    """给 claude / codex 生成一个带时区与代理的启动脚本。"""
    tool = str(tool or "").strip().lower()
    if tool not in ("claude", "codex"):
        return False, f"未知工具：{tool or '(空)'}"
    cc = str(cc or "").strip().upper()
    iana = CC_TZ.get(cc, ("", ""))[1] or "UTC"
    port = int(port or 0)
    if not 1 <= port <= 65535:
        return False, "这个账号还没有本地端口 —— 先锁一个出口"
    LAUNCH_DIR.mkdir(parents=True, exist_ok=True)
    stem = "-".join(x for x in (tool, slug(name)) if x)
    extra = ""
    if tool == "claude":
        extra = ("rem 用官方端点最稳；用第三方中转时 Claude Code 会把时区写进 system prompt\n"
                 'if not defined ANTHROPIC_BASE_URL set "ANTHROPIC_BASE_URL=https://api.anthropic.com"'
                 if IS_WINDOWS else
                 "# 用官方端点最稳；用第三方中转时 Claude Code 会把时区写进 system prompt\n"
                 '[ -n "$ANTHROPIC_BASE_URL" ] || export ANTHROPIC_BASE_URL="https://api.anthropic.com"')
    if IS_WINDOWS:
        path = LAUNCH_DIR / (stem + ".cmd")
        data = TEMPLATE.format(iana=iana, extra=extra, exe=tool, port=port).replace("\n", "\r\n")
        blob = data.encode("utf-8")
    else:
        path = LAUNCH_DIR / (stem + ".sh")
        blob = TEMPLATE_SH.format(iana=iana, extra=extra, exe=tool, port=port).encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(blob)
    if not IS_WINDOWS:
        tmp.chmod(0o755)
    tmp.replace(path)
    return True, str(path)


def open_now(exe: str, args: list[str], spawn: Callable[..., Any] | None = None) -> bool:
    """直接把这个浏览器拉起来（不写脚本也能用）。"""
    spawn = spawn or subprocess.Popen
    try:
        kw: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if IS_WINDOWS:
            kw["creationflags"] = 0x00000008   # DETACHED_PROCESS
        spawn([exe] + list(args), **kw)
        return True
    except Exception as e:  # noqa: BLE001 - 拉不起来只影响体验，不能炸
        log.warning("拉起浏览器失败 %s: %s", exe, e)
        return False


__all__ = [
    "LAUNCH_DIR", "BROWSER_DIR", "slug", "find_browser", "browser_profile_dir",
    "browser_args", "browser_script", "tool_script", "open_now",
]
