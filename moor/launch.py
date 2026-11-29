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
import re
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


def browser_profile_dir(key: str) -> Path:
    """一个账号一份浏览器配置目录（cookie 不串）。

    key 必须是账号 id，不是显示名：显示名能改、能重名、能全是符号。
    按显示名走后，改个名字登录态就丢，两个同名账号还会共用一个目录串 cookie。
    """
    folder = BROWSER_DIR / slug(key)
    try:
        folder.mkdir(parents=True, exist_ok=True)   # 先建好：用户能直接去看里面有什么
    except OSError as e:
        log.debug("建配置目录失败：%s", e)
    return folder


def profile_dir_for(key: str, name: str = "") -> Path:
    """这个账号现在该用哪个浏览器配置目录 —— 该回退到旧目录时就回退。

    正常情况是 browser/<id>。两种情况不能只看 <id>，否则升级完等于把人踢下线：
    - 两个账号同名：当年共用 browser/<显示名>，迁移时判定「分不清归谁」原地没搬；
    - 迁移时浏览器正占着目录，改名失败，等你下次启动再搬。
    只要 <id> 目录还没有内容、而旧的 <显示名> 目录里有东西，就用旧的：
    反正迁移逻辑下一次启动还会把两个人的同名目录单独处理，登录态先别丢。
    """
    fresh = BROWSER_DIR / slug(key)
    legacy = BROWSER_DIR / slug(str(name or key or ""))
    if fresh.is_dir() and not _empty_dir(fresh):
        return fresh
    if legacy != fresh and legacy.is_dir() and not _empty_dir(legacy):
        return legacy
    return browser_profile_dir(key)


def browser_args(port: int, profile_dir: Any) -> list[str]:
    """Chrome / Edge 的启动参数：只让这个实例走某个本地端口。"""
    port = int(port or 0)
    return [
        f"--proxy-server=http://127.0.0.1:{port}",
        f"--proxy-bypass-list=<-loopback>",   # 回环也不直连，否则本地服务逃出代理
        f"--user-data-dir={Path(profile_dir)}",
        # 不加这条，浏览器的 WebRTC 会绕过代理用自己的 UDP 把真实 IP 报给网站：
        # 出口锁了、IP 还是漏的，整套等于白做。
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
    ]


def _write_script(path: Path, blob: bytes) -> bool:
    """原子写一个脚本；内容和盘上一样就不写（启动时整目录对账，别每次都刷一遍）。"""
    try:
        if path.read_bytes() == blob:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(blob)
    if not IS_WINDOWS:
        tmp.chmod(0o755)
    tmp.replace(path)
    return True


def browser_script(kind: str, exe: str, port: int, profile_dir: Any,
                   path: Path | None = None) -> Path:
    """写一个双击就开的脚本（Windows: .cmd，其它: .sh）。

    path 给定时写到那个文件（升级时就地重写旧快捷方式，用户桌面上的链接不断）。
    """
    args = browser_args(port, profile_dir)
    if IS_WINDOWS:
        path = path or LAUNCH_DIR / ("browser-" + slug(Path(profile_dir).name) + ".cmd")
        body = "@echo off\r\nchcp 65001 >nul\r\nrem 由 Moor 生成：这个窗口只走 127.0.0.1:%d，配置目录独立\r\n" % int(port or 0)
        body += 'start "" "%s" %s\r\n' % (exe, " ".join('"%s"' % a if " " in a else a for a in args))
    else:
        path = path or LAUNCH_DIR / ("browser-" + slug(Path(profile_dir).name) + ".sh")
        body = "#!/bin/sh\n# 由 Moor 生成：这个窗口只走 127.0.0.1:%d，配置目录独立\nexec %s %s \"$@\"\n" % (
            int(port or 0), shlex.quote(exe), " ".join(shlex.quote(a) for a in args))
    _write_script(Path(path), body.encode("utf-8"))
    return Path(path)


def tool_script(tool: str, cc: str, port: int, key: str = "",
                path: Path | None = None) -> tuple[bool, str]:
    """给 claude / codex 生成一个带时区与代理的启动脚本。

    key 是账号 id（同样不用显示名）：两个账号同名时脚本会互相覆盖，
    改名之后又会生成第二份，用户不知道哪份是对的。
    """
    tool = str(tool or "").strip().lower()
    if tool not in ("claude", "codex"):
        return False, f"未知工具：{tool or '(空)'}"
    cc = str(cc or "").strip().upper()
    iana = CC_TZ.get(cc, ("", ""))[1] or "UTC"
    port = int(port or 0)
    if not 1 <= port <= 65535:
        return False, "这个账号还没有本地端口 —— 先锁一个出口"
    stem = "-".join(x for x in (tool, slug(key)) if x)
    extra = ""
    if tool == "claude":
        extra = ("rem 用官方端点最稳；用第三方中转时 Claude Code 会把时区写进 system prompt\n"
                 'if not defined ANTHROPIC_BASE_URL set "ANTHROPIC_BASE_URL=https://api.anthropic.com"'
                 if IS_WINDOWS else
                 "# 用官方端点最稳；用第三方中转时 Claude Code 会把时区写进 system prompt\n"
                 '[ -n "$ANTHROPIC_BASE_URL" ] || export ANTHROPIC_BASE_URL="https://api.anthropic.com"')
    if IS_WINDOWS:
        path = Path(path) if path else LAUNCH_DIR / (stem + ".cmd")
        data = TEMPLATE.format(iana=iana, extra=extra, exe=tool, port=port).replace("\n", "\r\n")
        blob = data.encode("utf-8")
    else:
        path = Path(path) if path else LAUNCH_DIR / (stem + ".sh")
        blob = TEMPLATE_SH.format(iana=iana, extra=extra, exe=tool, port=port).encode("utf-8")
    _write_script(path, blob)
    return True, str(path)


# ——— 升级：0.3.3 / 0.4.0 按显示名起的目录与脚本 ———

#: 只动自己生成的脚本：看见这些标记才改，用户手写的 .cmd / .sh 一个字都不碰
_MARKERS = ("由 Moor 生成", "由 VPN Tray 生成")
_PORT_RE = re.compile(r"127\.0\.0\.1:(\d{2,5})")


def _empty_dir(folder: Path) -> bool:
    try:
        return folder.is_dir() and not any(folder.iterdir())
    except OSError:
        return False


def migrate_profile_dirs(profiles: list) -> list[tuple[str, str]]:
    """把旧版按显示名建的浏览器配置目录改名成按 id 的，升级不掉登录。

    只在能确定归属时才搬：
    - 两个账号同名 → 当年本来就共用一个目录，分不清该归谁，原地不动；
    - 旧目录名恰好是另一个账号的 id → 那是别人的新目录，不动；
    - 新目录已经有内容（用户在新版里登录过）→ 以新的为准，不覆盖。
    目录被正在运行的浏览器占着时改名会失败：记一笔，下次启动再试。
    返回 [(旧名, 新名)]。
    """
    moved: list[tuple[str, str]] = []
    if not BROWSER_DIR.is_dir():
        return moved
    ids = {slug(str(p.get("id") or "")) for p in profiles or [] if isinstance(p, dict)}
    owners: dict[str, list[str]] = {}
    for p in profiles or []:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        pid = str(p.get("id"))
        # 旧版的取名口径：name 为空时退回 id（0.4.0 的 app.access 就是这么算的）
        owners.setdefault(slug(str(p.get("name") or pid)), []).append(pid)
    for old_key, pids in owners.items():
        if len(pids) != 1:
            log.info("浏览器目录 %s 当年被 %d 个同名账号共用，不知道归谁，不搬", old_key, len(pids))
            continue
        new_key = slug(pids[0])
        if old_key == new_key or old_key in ids:
            continue
        old, new = BROWSER_DIR / old_key, BROWSER_DIR / new_key
        if not old.is_dir():
            continue
        if new.exists():
            if not _empty_dir(new):
                continue
            try:
                new.rmdir()            # 新版点按钮时预先建的空目录，让位给旧的
            except OSError:
                continue
        try:
            old.rename(new)
            moved.append((old_key, new_key))
            log.info("浏览器配置目录 %s → %s（改用账号 id）", old_key, new_key)
        except OSError as e:
            log.warning("浏览器配置目录 %s 搬不动（浏览器还开着？）：%s；下次启动再试", old_key, e)
    return moved


def upgrade_scripts(profiles: list, ports: dict, loc_of: Callable[[str], str]) -> list[str]:
    """把 data/launchers/ 里旧版生成的脚本就地重写成当前版本。

    旧脚本有两个问题：浏览器那份没有禁 WebRTC 直连（会漏真实 IP），配置目录
    指向按显示名起的旧目录。用户的桌面快捷方式指着这些文件，所以**不改名、不删，
    原地重写内容**：靠脚本里写死的 127.0.0.1:端口 认出它属于哪个账号
    （端口自 0.4.1 起固定写在档案里，不会再挪）。
    认不出（端口对不上任何账号、账号没锁 IP、文件不是 Moor 生成的）就不碰。
    返回被重写的文件名。
    """
    done: list[str] = []
    if not LAUNCH_DIR.is_dir():
        return done
    by_port = {int(v): str(k) for k, v in (ports or {}).items() if v}
    profs = {str(p.get("id")): p for p in profiles or [] if isinstance(p, dict)}
    browser: list[tuple[str, str]] = []
    for path in sorted(LAUNCH_DIR.iterdir()):
        if path.suffix not in (".cmd", ".sh") or not path.is_file():
            continue
        try:
            before = path.read_bytes()
        except OSError:
            continue
        text = before.decode("utf-8", errors="replace")
        if not any(m in text for m in _MARKERS):
            continue
        hit = _PORT_RE.search(text)
        pid = by_port.get(int(hit.group(1))) if hit else None
        prof = profs.get(pid or "")
        if not prof or not str(prof.get("locked_ip") or ""):
            continue
        port = int(hit.group(1))
        name = path.name.lower()
        try:
            if name.startswith("browser-"):
                if not browser:
                    browser.append(find_browser())
                kind, exe = browser[0]
                if not exe:
                    continue
                browser_script(kind, exe, port,
                              profile_dir_for(pid, str(prof.get("name") or "")), path=path)
            elif name.startswith(("claude-", "codex-")):
                tool = name.split("-", 1)[0]
                ok, _ = tool_script(tool, loc_of(str(prof.get("locked_ip") or "")), port, pid,
                                    path=path)
                if not ok:
                    continue
            else:
                continue
            if path.read_bytes() != before:
                done.append(path.name)
        except OSError as e:
            log.warning("重写旧脚本 %s 失败：%s", path.name, e)
    if done:
        log.info("旧版启动脚本已就地更新：%s", "、".join(done))
    return done


def open_folder(target: Any) -> bool:
    """在文件管理器里打开一个目录 —— 「脚本在哪」这个问题一句按钮就答了。"""
    folder = Path(target)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        log.debug("建目录失败：%s", e)
    if IS_WINDOWS:
        cmd = ["explorer", str(folder)]
    elif sys.platform == "darwin":
        cmd = ["open", str(folder)]
    else:
        cmd = ["xdg-open", str(folder)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:  # noqa: BLE001 - 打不开只是提示，不该让调用方崩
        log.warning("打开目录失败：%s", e)
        return False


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
    "profile_dir_for",
    "browser_args", "browser_script", "tool_script", "open_now",
    "migrate_profile_dirs", "upgrade_scripts",
]
