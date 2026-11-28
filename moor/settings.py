"""设置：一个 JSON 文件，一份 DEFAULTS 当 schema。

Moor 只保留会改变行为的那几个键。手改坏的 settings.json 不会让程序起不来——
类型不符一律回落默认值，并把被修正的键记到 fixed 里带回界面。
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
import threading
from typing import Any

from .paths import SETTINGS, ensure_dirs

log = logging.getLogger("settings")

DEFAULTS: dict[str, Any] = {
    # 默认端口刻意避开 7891/9091：那是主流客户端的默认口，撞上就会互相抢。
    # 抢输的一方用户看到的是「网全断了」，而他并不知道是谁干的。
    "mixed_port": 17991,
    "controller_port": 17992,
    "ui_port": 7911,   # 7900 常被 mihomo 的 DNS 监听占着（VPNTray 就占了）
    "secret": "",
    "kernel_path": "",
    "sub_url": "",
    "sub_ua": "clash.meta",
    # 备用订阅：主订阅拉不动时按顺序顶上。sub_url 永远是用户填的那条，
    # 程序不会偷偷把它改成备用地址 —— 主恢复了下一次导入就回主。
    "sub_fallbacks": [],
    # 上一次实际生效的地址（只用于展示与诊断，不参与任何判断）。
    "sub_used": "",
    "main_group": "出口",
    "sticky": True,
    "probe_interval": 600,
    # 探针 BAD 之后的复查间隔（夹 15–300）。节点在两次巡检之间挂掉时，靠它把
    # 最坏空窗从「一个 probe_interval」压到 30 秒级。
    "retry_interval": 30,
    "purity_floor": 60,
    "drift_alert": True,
    # 开机自启：意图存这里，注册表里是实况。启动时对账（autostart.sync），
    # 所以用户挪了 exe、或手动删了 Run 项，下一次启动会自动修好或自动清掉。
    "autostart": False,
    # 外观：auto 跟系统，light / dark 是用户按下的那个键。
    "theme": "auto",
    "lang": "auto",
    "view": "simple",
    # 更新检查：打包版启动后悄悄问一次 GitHub（一天最多一次）。关掉就完全不联网。
    "update_check": True,
    "update_checked_at": 0,
    "update_latest": "",
    "port_base": 17891,
}

_BOOLS = [k for k, v in DEFAULTS.items() if isinstance(v, bool)]
_INTS = [k for k, v in DEFAULTS.items() if isinstance(v, int) and not isinstance(v, bool)]


def port_setting(settings: Any, key: str, default: int) -> int:
    """端口必须是 1024..65535 的整数，脏值回落默认值。"""
    try:
        value = int(settings.get(key, default))
    except (TypeError, ValueError):
        return default
    return value if 1024 <= value <= 65535 else default


def _coerce(key: str, value: Any) -> tuple[Any, bool]:
    """按默认值类型收敛，返回 (值, 是否被改过)。"""
    default = DEFAULTS[key]
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value, False
        if isinstance(value, (int, float)):
            return bool(value), True
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("1", "true", "on", "yes"):
                return True, False
            if low in ("0", "false", "off", "no", ""):
                return False, False
        return default, True
    if isinstance(default, int):
        try:
            return int(value), False
        except (TypeError, ValueError):
            return default, True
    if isinstance(default, str):
        if value is None:
            return default, True
        return str(value), not isinstance(value, str)
    if isinstance(default, list):
        # 只用于 sub_fallbacks：字符串按行切开，非字符串一律丢弃，
        # 手改坏的 settings.json 不能把地址列表变成别的东西。
        if value is None:
            return list(default), True
        items = value.splitlines() if isinstance(value, str) else value
        if not isinstance(items, (list, tuple)):
            return list(default), True
        out: list[str] = []
        changed = isinstance(value, str)
        for item in items:
            if not isinstance(item, str):
                changed = True
                continue
            text = item.strip()
            if not text:
                changed = True
                continue
            if text in out:
                changed = True
                continue
            out.append(text)
        return out, changed
    return value, False


class Settings(dict):
    """dict 子类：kernel 用 settings.get("main_group")，configgen 也当字典用。"""

    def __init__(self, path=None) -> None:
        super().__init__()
        self._path = path or SETTINGS
        self._lock = threading.RLock()
        self.fixed: list[str] = []
        self.load()

    def load(self) -> None:
        raw: dict = {}
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("设置文件读不动，按默认值启动：%s", e)
        self.fixed = []
        with self._lock:
            self.clear()
            for key, default in DEFAULTS.items():
                value, changed = _coerce(key, raw.get(key, default))
                self[key] = value
                if changed:
                    self.fixed.append(key)
            for key, value in raw.items():
                if key not in DEFAULTS:
                    self[key] = value
            if not self.get("secret"):
                self["secret"] = secrets.token_hex(16)
                self.fixed.append("secret")
        if self.fixed:
            log.info("设置已收敛：%s", ", ".join(self.fixed))

    def save(self) -> bool:
        try:
            ensure_dirs()
            fd, tmp = tempfile.mkstemp(prefix=".settings-", dir=str(self._path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(dict(self), f, ensure_ascii=False, indent=2)
                os.replace(tmp, self._path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
            return True
        except OSError as e:
            log.warning("设置写不进去：%s", e)
            return False

    def set(self, **kw) -> list[str]:
        """批量写，返回类型不对而被回落的键名。"""
        bad: list[str] = []
        with self._lock:
            for key, value in kw.items():
                if key in DEFAULTS:
                    coerced, changed = _coerce(key, value)
                    # 「整理」和「回落」是两件事：列表被去重去空行属于正常整理，
                    # 只有真被换成默认值（或类型不符）才算坏值。
                    fell_back = changed and coerced == DEFAULTS[key]
                    if value not in (None, "") and (
                        fell_back or (changed and not isinstance(DEFAULTS[key], list))
                    ):
                        bad.append(key)
                    self[key] = coerced
                else:
                    self[key] = value
        self.save()
        return bad

    @property
    def mixed_port(self) -> int:
        return port_setting(self, "mixed_port", 7891)

    @property
    def controller_port(self) -> int:
        return port_setting(self, "controller_port", 9091)

    @property
    def port_base(self) -> int:
        return port_setting(self, "port_base", 17891)


__all__ = ["Settings", "DEFAULTS", "port_setting"]
