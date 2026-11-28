"""出口守卫：把画像、档案、探针、自洽串成一条业务线。

三条硬规矩（每一条都是踩出来的）：
 1) 重建画像必须独占内核。上一次 55 个节点全部假失败，就是有个后台任务在
    同一个 selector 上抢，两边互相打断。
 2) 粘性拦截只作用于 AI- 开头的组。主组随便切，每个档案有自己的组和端口。
 3) 出口 IP 一变立刻说，说清楚哪个档案、从哪到哪。漂移是这件事里最贵的错误。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from . import ai_exitmap, aiaccounts, aiconsist, aiprobe

log = logging.getLogger("sticky")

GROUP_PREFIX = aiaccounts._GROUP_PREFIX
BUILD_BUDGET_S = 300


def _setting(settings: Any, key: str, default: Any) -> Any:
    try:
        value = settings.get(key, default)
    except Exception:  # noqa: BLE001
        return default
    return default if value is None else value


class Sticky:
    def __init__(self, settings, api, *, port: int = 7891,
                 notify: Callable[[str, str], None] | None = None,
                 busy: Callable[[], bool] | None = None) -> None:
        self.settings = settings
        self.api = api
        self.port = int(port)
        self._notify = notify or (lambda *a: None)
        self._busy = busy or (lambda: False)
        self._lock = threading.RLock()
        self._last_probe = 0.0
        self._v6_notified = ""
        self._building = False
        self._progress: tuple[int, int, str, str] = (0, 0, "", "")
        self.db = aiaccounts.load()

    # ── 基础 ───────────────────────────────────────────
    def reload(self) -> dict:
        self.db = aiaccounts.load()
        return self.db

    def profiles(self) -> list:
        return list(self.db.get("profiles") or [])

    def exitmap(self) -> dict | None:
        return ai_exitmap.load()

    def interval(self) -> int:
        try:
            value = int(_setting(self.settings, "probe_interval", 600))
        except (TypeError, ValueError):
            value = 600
        return max(120, min(3600, value))

    @property
    def building(self) -> bool:
        return self._building

    # ── 粘性拦截 ───────────────────────────────────────
    def guard_select(self, name: str, group: str = "") -> tuple:
        if not bool(_setting(self.settings, "sticky", True)):
            return True, ""
        g = str(group or "")
        if not g.startswith(GROUP_PREFIX):
            return True, ""
        pid = g[len(GROUP_PREFIX):]
        prof = aiaccounts.get(self.db, pid)
        if prof is None:
            return True, ""
        ok, why = aiaccounts.assign_node(prof, name, self.exitmap())
        if ok:
            prof["bind_node"] = name
            aiaccounts.save(self.db)
        return ok, why

    # ── 漂移 + 探针 ────────────────────────────────────
    def tick(self, force: bool = False) -> dict:
        now = time.time()
        if not force and now - self._last_probe < self.interval():
            return {"skipped": True}
        self._last_probe = now
        out: dict = {"exit": None, "drifts": [], "probes": 0, "healed": []}
        info = ai_exitmap.trace_exit(self.port)
        ip = str((info or {}).get("ip") or "")
        if ip:
            out["exit"] = info
        if ip and ai_exitmap.is_v6(ip) and self._v6_notified != ip:
            self._v6_notified = ip
            out["v6"] = True
            self._notify("出口是 IPv6",
                         ip + " —— 地址族一变多数服务会当成新设备，建议换 IPv4 出口的节点重锁")

        interval_s = self.interval()
        touched = False
        for prof in self.profiles():
            if not bool(prof.get("enabled", True)):
                continue
            if ip:
                ent = aiaccounts.note_exit(prof, ip)
                if ent:
                    out["drifts"].append({"id": prof.get("id"), "from": ent.get("from"),
                                          "to": ent.get("to"), "locked": ent.get("locked")})
                    if bool(_setting(self.settings, "drift_alert", True)):
                        self._notify("出口漂移：" + str(prof.get("name") or prof.get("id")),
                                     str(ent.get("from")) + " → " + str(ent.get("to"))
                                     + "，锁定的是 " + str(ent.get("locked")))
                touched = True
            svc = str(prof.get("service") or "")
            result = aiprobe.cached(svc, ip, interval_s) if ip else None
            if result is None and ip:
                result = aiprobe.probe(svc, self.port)
                aiprobe.remember(result, ip)
                out["probes"] = int(out["probes"]) + 1
            if result:
                prof.setdefault("last_probe", {})[svc] = result
                touched = True
                if str(result.get("state") or "") in aiprobe.BAD:
                    healed = self.heal_one(prof)
                    if healed.get("healed"):
                        out["healed"].append(healed)
                        touched = True
        if touched:
            aiaccounts.save(self.db)
        return out

    def heal_one(self, prof: dict) -> dict:
        """把档案从死掉的节点挪到同一出口池里另一个活着的节点上。

        只有在「换节点但 IP 不变」时才有意义 —— 换到别的 IP 等于换设备，
        那是用户要自己决定的事，软件不做。
        """
        group = str(prof.get("bind_group") or "")
        if not group:
            return {"healed": False, "reason": "no-group"}

        def alive(node: str) -> bool:
            try:
                delay = self.api.delay(node, "http://www.gstatic.com/generate_204", 4000)
                return int(delay or 0) > 0
            except Exception:  # noqa: BLE001
                return False

        out = aiaccounts.heal_same_ip(prof, self.exitmap(), alive,
                                      lambda node: self.api.select(group, node))
        if out.get("healed"):
            prof["bind_node"] = out.get("node")
            self._notify("已换到同出口的节点：" + str(prof.get("name") or prof.get("id")),
                         str(out.get("from")) + " → " + str(out.get("node"))
                         + "（出口 IP 没变：" + str(out.get("ip")) + "）")
            log.info("同池热切 %s: %s → %s", prof.get("id"), out.get("from"), out.get("node"))
        return out

    # ── 画像重建 ───────────────────────────────────────
    def rebuild(self, nodes: list, group: str = "", force: bool = False,
                on_progress: Callable[[int, int, str, str], None] | None = None) -> dict:
        group = group or str(_setting(self.settings, "main_group", "出口"))
        if self._building:
            return {"ok": False, "error": "画像正在重建中"}
        # force=True 表示调用方已经用更强的锁把内核独占了（App 的 _work），
        # 此时再问 busy() 只会问到自己，永远拿不到。
        if not force and self._busy():
            return {"ok": False, "error": "内核正被其它任务占用，稍后再试"}
        with self._lock:
            self._building = True
        cur = ""
        try:
            try:
                cur = self.api.current(group)
            except Exception:  # noqa: BLE001
                cur = ""

            def _prog(done: int, total: int, name: str, stage: str) -> None:
                self._progress = (done, total, name, stage)
                if on_progress:
                    on_progress(done, total, name, stage)

            exitmap = ai_exitmap.build(nodes, self.api, self.port, group=group,
                                       budget_s=BUILD_BUDGET_S, on_progress=_prog)
            ai_exitmap.save(exitmap)
            for prof in self.profiles():
                aiaccounts.refresh_pool(prof, exitmap)
            aiaccounts.save(self.db)
            log.info("出口画像完成：%d 个出口 / %d 个节点可用（失败 %d）",
                     len(exitmap.get("exits") or {}), exitmap.get("nodes_ok") or 0,
                     len(exitmap.get("failed") or {}))
            return {"ok": True, "exitmap": exitmap}
        except Exception as e:  # noqa: BLE001
            log.warning("出口画像失败: %s", e)
            return {"ok": False, "error": str(e)[:300]}
        finally:
            if cur:
                try:
                    self.api.select(group, cur)
                except Exception:  # noqa: BLE001
                    log.warning("画像结束后切回 %s 失败", cur)
            with self._lock:
                self._building = False
                self._progress = (0, 0, "", "")

    # ── 给界面看的状态 ─────────────────────────────────
    def exit_ip(self) -> str:
        exitmap = self.exitmap()
        if not exitmap:
            return ""
        try:
            cur = str(self.api.current(str(_setting(self.settings, "main_group", "出口"))) or "")
        except Exception:  # noqa: BLE001
            cur = ""
        return ai_exitmap.ip_of(exitmap, cur) if cur else ""

    def loc(self) -> str:
        exitmap = self.exitmap()
        if not exitmap:
            return ""
        ip = self.exit_ip()
        return ai_exitmap.loc_of(exitmap, ip) if ip else ""

    def state(self) -> dict:
        exitmap = self.exitmap()
        fresh = ai_exitmap.freshness(exitmap) if exitmap else {"ok": False}
        loc = self.loc()
        profiles = self.profiles()
        svc = str((profiles[0].get("service") if profiles else "") or "anthropic")
        try:
            consist = aiconsist.check(svc, loc)
        except Exception as e:  # noqa: BLE001
            consist = {"items": [], "score": 0, "ok": True, "error": str(e)[:120]}
        done, total, name, stage = self._progress
        return {
            "sticky": bool(_setting(self.settings, "sticky", True)),
            "view": str(_setting(self.settings, "view", "simple")),
            "port_base": int(_setting(self.settings, "port_base", 17891) or 17891),
            "probe_interval": self.interval(),
            "building": self._building,
            "progress": {"done": done, "total": total, "node": name, "stage": stage},
            "exitmap": {
                "exists": bool(exitmap),
                "built_at": (exitmap or {}).get("built_at"),
                "age_s": fresh.get("age_s"),
                "stale": fresh.get("stale", True),
                "exits": len((exitmap or {}).get("exits") or {}),
                "nodes_ok": (exitmap or {}).get("nodes_ok") or 0,
                "v6_nodes": len(ai_exitmap.v6_nodes(exitmap)),
                "failed": len((exitmap or {}).get("failed") or {}),
            },
            "profiles": [aiaccounts.summary(p) for p in profiles],
            "consist": consist,
        }

    def pool_of(self, ip: str) -> list:
        return ai_exitmap.pool(self.exitmap(), ip)

    def save(self) -> None:
        aiaccounts.save(self.db)


__all__ = ["Sticky", "BUILD_BUDGET_S", "GROUP_PREFIX"]
