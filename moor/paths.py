"""集中管理运行时路径。

Moor 的目录约定与绿色软件一致：程序在哪，data 就在哪。
data 不可写时回退到用户数据目录（Windows %LOCALAPPDATA%\\Moor、macOS
~/Library/Application Support/Moor、其它 $XDG_DATA_HOME/moor 或
~/.local/share/moor，见 app_data_dir），并把原因带到界面上，
否则用户会看到「一切正常，但什么都没存下来」。
"""
from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

if getattr(sys, "frozen", False):  # PyInstaller
    APP_ROOT = Path(sys.executable).resolve().parent
    _CODE_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT))
else:
    APP_ROOT = Path(__file__).resolve().parent.parent
    _CODE_ROOT = APP_ROOT

ROOT = APP_ROOT
BIN = ROOT / "bin"
UI = ROOT / "ui"

IS_WINDOWS = os.name == "nt"


def app_data_dir(platform: str = sys.platform,
                 env: Mapping[str, str] | None = None,
                 home: Path | None = None) -> Path:
    r"""跨平台的应用数据目录（data 不可写时的回退位置）。

    绿色软件优先用程序目录下的 data/，只有那里写不进才回退到这里，
    所以这里必须挑一个「删了程序也还在、且符合平台惯例」的位置：
      · Windows：%LOCALAPPDATA%\Moor（没有就用 ~\Moor）
      · macOS：~/Library/Application Support/Moor
      · 其它（Linux/BSD）：$XDG_DATA_HOME/moor，缺省 ~/.local/share/moor
    """
    env = os.environ if env is None else env
    home = Path.home() if home is None else Path(home)
    if platform.startswith("win"):
        base = str(env.get("LOCALAPPDATA") or "").strip()
        return (Path(base) if base else home) / "Moor"
    if platform == "darwin":
        return home / "Library" / "Application Support" / "Moor"
    xdg = str(env.get("XDG_DATA_HOME") or "").strip()
    # XDG 规范要求绝对路径；相对值当没设，否则目录会跟着 cwd 漂
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".local" / "share"
    return base / "moor"


def kernel_exe_name(platform: str = sys.platform) -> str:
    """内核文件名：Windows 带 .exe，其余平台没有后缀。"""
    return "mihomo.exe" if platform.startswith("win") else "mihomo"


APPDATA_DIR = app_data_dir()

_PRIMARY_DATA = ROOT / "data"


def _probe_writable(directory: Path) -> tuple[bool, str]:
    """真写一次再判断，而不是看 os.access。

    os.access 在 Windows 上反映 ACL 的有效权限，再叠加 UAC 文件虚拟化，
    装在 Program Files 时它会说目录可写，真写才抛 PermissionError。
    """
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, "建不出目录：" + str(e)
    name = ""
    try:
        fd, name = tempfile.mkstemp(prefix=".wtest-", dir=str(directory))
        try:
            os.write(fd, b"x")
        finally:
            os.close(fd)
    except OSError as e:
        return False, "写不进：" + str(e)
    finally:
        if name:
            try:
                os.unlink(name)
            except OSError:
                pass
    return True, ""


FALLBACK_ACTIVE = False
DATA_DIR_REASON = ""
DATA_DIR = _PRIMARY_DATA

_write_ok, _write_why = _probe_writable(_PRIMARY_DATA)
if not _write_ok:
    _fallback = APPDATA_DIR / "data"
    _fb_ok, _fb_why = _probe_writable(_fallback)
    if _fb_ok:
        FALLBACK_ACTIVE = True
        DATA_DIR = _fallback
        DATA_DIR_REASON = str(_PRIMARY_DATA) + " 不可写（" + _write_why + "），已改用 " + str(_fallback)
    else:
        DATA_DIR_REASON = (
            str(_PRIMARY_DATA) + " 不可写（" + _write_why + "）；回退目录 "
            + str(_fallback) + " 也不可写（" + _fb_why + "）"
        )
    try:
        import logging

        logging.getLogger("paths").warning("数据目录回退：%s", DATA_DIR_REASON)
    except Exception:  # noqa: BLE001
        pass

DATA = DATA_DIR
LOGS = DATA / "logs"

MIHOMO = BIN / kernel_exe_name()
GEOIP = BIN / "GeoIP.dat"
GEOSITE = BIN / "GeoSite.dat"
MMDB = BIN / "country.mmdb"

CONFIG = DATA / "config.yaml"
SUB_CACHE = DATA / "sub_cache.yaml"
SETTINGS = DATA / "settings.json"
KERNEL_LOG = LOGS / "kernel.log"
APP_LOG = LOGS / "app.log"
LOCK_FILE = DATA / "app.lock"

EXITMAP = DATA / "exitmap.json"
ACCOUNTS = DATA / "accounts.json"
PROBE_CACHE = DATA / "probe_cache.json"
PURITY = DATA / "purity.json"


def ensure_dirs() -> list[str]:
    """建好运行时目录，返回建不出来的清单（空列表 = 正常）。"""
    failed: list[str] = []
    for d in (DATA, LOGS, APPDATA_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            import logging

            logging.getLogger("paths").warning("创建目录失败 %s: %s", d, e)
            failed.append(str(d) + ": " + str(e))
    return failed


def fallback_state() -> dict:
    return {
        "data_dir": str(DATA),
        "data_dir_fallback": FALLBACK_ACTIVE,
        "data_dir_reason": DATA_DIR_REASON,
    }


def kernel_workdir_args() -> list[str]:
    """mihomo -d 需要在能找到地理数据文件的目录。"""
    return ["-d", str(DATA)]


def find_kernel(override: str = "") -> Path:
    """内核可执行文件：先看设置里的路径，再找 bin/，再找系统 PATH。"""
    if override:
        cand = Path(override)
        if cand.is_file():
            return cand
    # 两个平台的两种名字都试：绿色包里偶尔会被改名/换平台拷贝过来
    for cand in (MIHOMO, BIN / "mihomo", BIN / "mihomo.exe",
                 ROOT / "mihomo.exe", ROOT / "mihomo"):
        if cand.is_file():
            return cand
    import shutil

    hit = shutil.which("mihomo") or shutil.which("mihomo.exe")
    return Path(hit) if hit else MIHOMO


__all__ = [
    "ROOT", "BIN", "UI", "DATA", "LOGS", "MIHOMO", "GEOIP", "GEOSITE", "MMDB",
    "CONFIG", "SUB_CACHE", "SETTINGS", "KERNEL_LOG", "APP_LOG", "LOCK_FILE",
    "EXITMAP", "ACCOUNTS", "PROBE_CACHE", "PURITY", "APPDATA_DIR",
    "ensure_dirs", "kernel_workdir_args", "fallback_state", "find_kernel",
    "FALLBACK_ACTIVE", "DATA_DIR_REASON", "IS_WINDOWS",
    "app_data_dir", "kernel_exe_name",
]
