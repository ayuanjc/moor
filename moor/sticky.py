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
BUILD_BUDGET_MAX_S = 1800
# 画像预算按节点数放大：真机实测 3.5 秒/节点，写死 300 秒在 100 节点以上的订阅上
# 会把最后十几个节点判成「超预算未测」—— 画像缺一块，界面上还看不出缺了。
PER_NODE_BUDGET_S = 4
# 探针 BAD 之后的快速复查：默认 30 秒起，连续失败按 2 倍退避，最多退到
# probe_interval。节点真挂了要早点知道；但服务端正在挑战你的时候，把重试
# 打成高频请求只会更糟。
RETRY_MIN_S = 15
RETRY_MAX_S = 300


def build_budget(node_count: int) -> int:
    """按节点数算画像预算：max(300, 4 秒/节点)，封顶 30 分钟。

    封顶不是优化，是保险：2000 个节点的订阅按 4 秒算要 2.2 小时，那段时间内核是被
    独占的，用户点什么都得等 —— 宁可这一轮少测一些，也不能把内核锁到失去意义。
    """
    n = max(0, int(node_count or 0))
    return min(max(BUILD_BUDGET_S, n * PER_NODE_BUDGET_S), BUILD_BUDGET_MAX_S)


def _setting(settings: Any, key: str, default: Any) -> Any:
    try:
        value = settings.get(key, default)
    except Exception:  # noqa: BLE001
        return default
    return default if value is None else value


class Sticky:
    def __init__(self, settings, api, *, port: int = 7891,
                 notify: Callable[[str, str], None] | None = None,
                 busy: Callable[[], bool] | None = None,
                 ports: Callable[[], dict] | None = None) -> None:
        self.settings = settings
        self.api = api
        self.port = int(port)
        self._notify = notify or (lambda *a: None)
        self._busy = busy or (lambda: False)
        # 档案 id → 本地监听端口。漂移必须按档案自己的端口量：混合端口上的出口
        # 属于主组，用它给所有档案对账，两个档案锁不同 IP 时每轮都报假漂移。
        self._ports = ports or (lambda: {})
        self._svc_drift: dict[str, str] = {}   # "pid|服务" → 上次报过的出口
        self._lock = threading.RLock()
        self._last_probe = 0.0
        self._due = 0.0                    # 下一次允许巡检的时刻（0 = 立刻）
        self._bad_streak = 0               # 连续 BAD 轮数，只用于退避
        self._bad_ids: set[str] = set()    # 上一轮 BAD 的档案：下一轮跳过缓存重探
        self._last_wait = 0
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

    def ports_map(self) -> dict[str, int]:
        """档案 id → 监听端口（只含真的写进配置的那种档案）。取不到就当没有。"""
        try:
            raw = self._ports() or {}
        except Exception as e:  # noqa: BLE001 - 端口表拿不到不该让巡检挂掉
            log.warning("读不到档案端口：%s", e)
            return {}
        out: dict[str, int] = {}
        for key, value in (raw.items() if isinstance(raw, dict) else ()):
            try:
                port = int(value)
            except (TypeError, ValueError):
                continue
            if port > 0:
                out[str(key)] = port
        return out

    def interval(self) -> int:
        try:
            value = int(_setting(self.settings, "probe_interval", 600))
        except (TypeError, ValueError):
            value = 600
        return max(120, min(3600, value))

    def retry_interval(self) -> int:
        """探针 BAD 之后的复查间隔（秒）——比 probe_interval 短一个量级。"""
        try:
            value = int(_setting(self.settings, "retry_interval", 30))
        except (TypeError, ValueError):
            value = 30
        return max(RETRY_MIN_S, min(RETRY_MAX_S, value))

    def next_check_in(self) -> float:
        """还有多少秒到下一次巡检：主循环靠它决定睡多久，不靠固定 20 秒。"""
        return max(0.0, self._due - time.time())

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
        if not force and now < self._due:
            return {"skipped": True}
        self._last_probe = now
        interval_s = self.interval()
        retry_s = self.retry_interval()
        out: dict = {"exit": None, "drifts": [], "probes": 0, "healed": [],
                     "bad": [], "next_check_s": interval_s,
                     "unmeasured": [], "service_drifts": []}
        info = ai_exitmap.trace_exit(self.port)
        ip = str((info or {}).get("ip") or "")
        if ip:
            out["exit"] = info
        # IPv6 出口只是标注，不算故障：双栈机场上 claude.ai / chatgpt.com 这类
        # 域名本来就优先走 v6，那个地址往往比 v4 更固定。真正要报警的是「同一个
        # 档案的出口 IP 变了」，那由下面的 note_exit 漂移检测负责。
        if ip and ai_exitmap.is_v6(ip):
            out["v6"] = True

        bad: set[str] = set()
        touched = False
        ports = self.ports_map()
        for prof in self.profiles():
            if not bool(prof.get("enabled", True)):
                continue
            pid = str(prof.get("id") or "")
            pport = int(ports.get(pid) or 0)
            # 这个档案自己的出口：走它自己的监听端口，域名用中性端点。分锁的域名
            # 会被 AND 规则挑到子组，用 claude.ai 量出来的不是主出口。
            pip = ""
            if pport:
                pip = str((ai_exitmap.trace_neutral(pport) or {}).get("ip") or "")
            if pip:
                ent = aiaccounts.note_exit(prof, pip)
                if ent:
                    out["drifts"].append({"id": prof.get("id"), "from": ent.get("from"),
                                          "to": ent.get("to"), "locked": ent.get("locked")})
                    if bool(_setting(self.settings, "drift_alert", True)):
                        self._notify("出口漂移：" + str(prof.get("name") or prof.get("id")),
                                     str(ent.get("from")) + " → " + str(ent.get("to"))
                                     + "，锁定的是 " + str(ent.get("locked")))
                touched = True
            else:
                # 没有监听端口的档案（停用 / 池子被滤空）量出来的是别人的出口
                out["unmeasured"].append(pid)
            # 分锁也要各自对账：锁在 A 的服务实际从 B 出去，比主出口漂移更该说。
            for svc_name, want in aiaccounts.service_locks(prof).items():
                got = ""
                if pport:
                    got = str((ai_exitmap.trace_exit(pport, service=svc_name) or {}).get("ip") or "")
                key = pid + "|" + svc_name
                if not got or got == want:
                    self._svc_drift.pop(key, None)
                    continue
                if self._svc_drift.get(key) != got:
                    self._svc_drift[key] = got
                    out["service_drifts"].append({"id": pid, "service": svc_name,
                                                  "locked": want, "to": got})
                    if bool(_setting(self.settings, "drift_alert", True)):
                        self._notify("分锁出口漂移："
                                     + str(prof.get("name") or pid),
                                     aiaccounts.SERVICE_LABEL.get(svc_name, svc_name)
                                     + " 锁定 " + want + "，实际 " + got)
            svc = str(prof.get("service") or "")
            # 上一轮这个档案是 BAD：这一轮跳过缓存直接重探。否则「30 秒复查」
            # 只是把上一轮写进缓存的那条 BAD 再读一遍 —— 复查就成了假的。
            recheck = pid in self._bad_ids
            # 探针只能经这个档案自己的端口。走混合端口时，被分锁的域名会被 AND
            # 规则挑到别人的子组、没分锁的走主组 —— 量到的都不是这个账号看到的
            # 结果。没有监听端口就不量：宁可空着，也不要拿别人的出口当结论。
            result = aiprobe.cached(svc, pip, interval_s) if (pip and not recheck) else None
            if pip and (result is None or recheck):
                result = aiprobe.probe(svc, pport)
                aiprobe.remember(result, pip)
                out["probes"] = int(out["probes"]) + 1
            if result:
                prof.setdefault("last_probe", {})[svc] = result
                touched = True
                if str(result.get("state") or "") in aiprobe.BAD:
                    bad.add(pid)
                    healed = self.heal_one(prof)
                    if healed.get("healed"):
                        out["healed"].append(healed)
                        touched = True
        if touched:
            aiaccounts.save(self.db)
        # 节奏：有 BAD 就按 retry_s 起、连续 BAD 指数退避（30 → 60 → 120 …），
        # 最多退到正常间隔；全好立刻回到 probe_interval。
        if bad:
            self._bad_streak += 1
            wait_s = min(interval_s, retry_s * (2 ** min(self._bad_streak - 1, 5)))
        else:
            self._bad_streak = 0
            wait_s = interval_s
        self._bad_ids = bad
        self._last_wait = int(wait_s)
        self._due = time.time() + wait_s
        out["bad"] = sorted(bad)
        out["next_check_s"] = int(wait_s)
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

            budget = build_budget(len(nodes))
            if len(nodes) * PER_NODE_BUDGET_S > BUILD_BUDGET_MAX_S:
                log.warning("节点太多（%d 个），画像预算封顶 %ss，后面一部分本轮测不到",
                            len(nodes), BUILD_BUDGET_MAX_S)
            exitmap = ai_exitmap.build(nodes, self.api, self.port, group=group,
                                       budget_s=budget, on_progress=_prog)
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
            "retry_interval": self.retry_interval(),
            "next_check_s": int(self.next_check_in()),
            "bad_streak": self._bad_streak,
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


__all__ = ["Sticky", "BUILD_BUDGET_S", "BUILD_BUDGET_MAX_S", "PER_NODE_BUDGET_S",
           "build_budget", "GROUP_PREFIX"]
