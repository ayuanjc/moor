"""Moor 的应用层：内核 + 订阅 + 档案 + 出口画像。

只有一件事：让一个 AI 账号在服务端看起来「一直是你」。
所以这里的每个动作都要回答同一个问题 —— 这次改动会不会改变出口 IP。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from . import ai_exitmap, aiaccounts, aiconsist, configgen, logger, paths, sticky as sticky_mod, subscription
from .api import ApiError, MihomoAPI
from .kernel import Kernel
from .settings import Settings

log = logging.getLogger("app")

VERSION = "0.2.0"

# mihomo /proxies 里 group 与节点混在一起，只能按 type 区分
GROUP_TYPES = {"Selector", "URLTest", "Fallback", "LoadBalance", "Relay",
               "Direct", "Reject", "Compatible", "Pass"}


class App:
    def __init__(self) -> None:
        paths.ensure_dirs()
        logger.setup()
        self.settings = Settings()
        self.api = MihomoAPI(port=self.settings.controller_port,
                             secret=str(self.settings.get("secret") or ""))
        self.kernel = Kernel(self.api, self.settings)
        self.sticky = sticky_mod.Sticky(
            self.settings, self.api, port=self.settings.mixed_port,
            notify=self._notify, busy=lambda: self._work)
        self._lock = threading.RLock()
        self._work = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_exit: dict = {}
        self._notes: list = []
        self._memo: tuple = (0.0, None)
        self._consist_cache: dict = {}
        self._sub = subscription.load_cache()
        self.started_at = int(time.time())

    # ── 生命周期 ───────────────────────────────────────
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="moor-main", daemon=True)
        self._thread.start()
        log.info("Moor %s 启动，数据目录 %s", VERSION, paths.DATA)

    def stop(self) -> None:
        self._stop.set()
        try:
            self.kernel.stop()
        except Exception as e:  # noqa: BLE001
            log.warning("停止内核失败: %s", e)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.kernel.running():
                    self.kernel.start()
                out = self.sticky.tick()
                if out.get("exit"):
                    self._last_exit = out["exit"]
            except Exception as e:  # noqa: BLE001
                log.warning("后台巡检失败: %s", e)
            self._stop.wait(20)

    def _notify(self, title: str, msg: str = "") -> None:
        text = (title + "：" + msg) if msg else title
        log.info("通知 %s", text)
        with self._lock:
            self._notes.append({"at": int(time.time()), "text": text})
            self._notes = self._notes[-20:]

    # ── 节点 ───────────────────────────────────────────
    def nodes(self) -> list:
        try:
            table = self.api.proxies()
        except ApiError:
            return []
        main = str(self.settings.get("main_group") or configgen.GROUP_MAIN)
        group = table.get(main) or {}
        names = list(group.get("all") or [])
        if not names:
            names = [n for n, v in table.items()
                     if isinstance(v, dict) and str(v.get("type")) not in GROUP_TYPES]
        return [n for n in names if str((table.get(n) or {}).get("type")) not in GROUP_TYPES]

    # ── 配置 ───────────────────────────────────────────
    def _build(self) -> dict:
        sub = self._sub if isinstance(self._sub, dict) else subscription.load_cache()
        return configgen.build(
            {"proxies": list(sub.get("proxies") or [])},
            self.settings,
            profiles=self.sticky.profiles(),
            exitmap=self.sticky.exitmap(),
        )

    def apply(self, why: str = "") -> tuple:
        sub = subscription.load_cache()
        if not sub.get("proxies"):
            return False, "还没有订阅：先去设置里填订阅地址"
        self._sub = sub
        cfg = self._build()
        target = configgen.write(cfg)
        if self.kernel.running():
            try:
                self.api.reload(str(target))
            except ApiError as e:
                return False, "配置写好了但内核没接受：" + str(e)[:160]
        log.info("配置已生效%s：%d 个节点，%d 个档案", ("（" + why + "）") if why else "",
                 len(cfg.get("proxies") or []), len(self.sticky.profiles()))
        self._memo = (0.0, None)
        return True, ""

    def import_sub(self, url: str, ua: str = "") -> tuple:
        if not url.strip():
            return False, "订阅地址是空的"
        try:
            sub = subscription.import_url(url.strip(), ua or str(self.settings.get("sub_ua") or "clash.meta"))
        except subscription.SubscriptionError as e:
            return False, str(e)
        except Exception as e:  # noqa: BLE001
            return False, "下载失败：" + str(e)[:160]
        self._sub = sub
        self.settings.set(sub_url=url.strip(), sub_ua=sub.get("_ua") or "")
        self._notify("订阅已导入", str(len(sub.get("proxies") or [])) + " 个节点")
        return self.apply("订阅")

    def kernel_start(self) -> tuple:
        ok = self.kernel.start()
        return (True, "") if ok else (False, "内核没起来，看 data/logs/kernel.log")

    def kernel_stop(self) -> tuple:
        self.kernel.stop()
        return True, ""

    def select_node(self, name: str) -> tuple:
        allowed, why = self.sticky.guard_select(name, str(self.settings.get("main_group") or ""))
        if not allowed:
            return False, why
        try:
            self.api.select(str(self.settings.get("main_group") or configgen.GROUP_MAIN), name)
        except ApiError as e:
            return False, str(e)[:160]
        return True, why

    # ── 档案 ───────────────────────────────────────────
    def save_profile(self, patch: dict) -> tuple:
        db = self.sticky.db
        pid = str(patch.get("id") or "").strip().lower()
        if not pid:
            pid = self._new_id(str(patch.get("service") or "anthropic"))
            patch = dict(patch, id=pid)
        ok, why = aiaccounts.validate(dict(aiaccounts.blank(pid, patch.get("service") or "anthropic"), **patch))
        if not ok:
            return False, why
        aiaccounts.upsert(db, patch)
        saved = aiaccounts.get(db, pid)
        if saved and saved.get("locked_ip"):
            aiaccounts.refresh_pool(saved, self.sticky.exitmap())
        aiaccounts.save(db)
        self.sticky.reload()
        ok, why2 = self.apply("档案")
        return (True, why2 or "")

    def _new_id(self, service: str) -> str:
        base = service or "account"
        used = {str(p.get("id")) for p in self.sticky.profiles()}
        if base not in used:
            return base
        i = 2
        while base + "-" + str(i) in used:
            i += 1
        return base + "-" + str(i)

    def delete_profile(self, pid: str) -> tuple:
        db = self.sticky.db
        if aiaccounts.get(db, pid) is None:
            return False, "没有这个档案"
        aiaccounts.remove(db, pid)
        aiaccounts.save(db)
        self.sticky.reload()
        return self.apply("删除档案")

    def lock(self, pid: str, ip: str = "") -> tuple:
        prof = aiaccounts.get(self.sticky.db, pid)
        if prof is None:
            return False, "没有这个档案"
        target = ip.strip() or self.sticky.exit_ip() or str(self._last_exit.get("ip") or "")
        if not target:
            return False, "还不知道当前出口 —— 先建一次出口画像"
        ok, why = aiaccounts.lock(prof, target)
        if not ok:
            return False, why
        aiaccounts.refresh_pool(prof, self.sticky.exitmap())
        aiaccounts.save(self.sticky.db)
        node = self._node_of(target)
        if node:
            prof["bind_node"] = node
            aiaccounts.save(self.sticky.db)
            try:
                self.api.select(str(prof.get("bind_group") or ""), node)
            except ApiError:
                pass
        ok2, note2 = self.apply("系泊")
        return True, ("" if ok2 else note2)

    def _node_of(self, ip: str) -> str:
        cur = ""
        try:
            cur = str(self.api.current(str(self.settings.get("main_group") or configgen.GROUP_MAIN)) or "")
        except ApiError:
            cur = ""
        if cur and ai_exitmap.ip_of(self.sticky.exitmap(), cur) == ip:
            return cur
        pool = self.sticky.pool_of(ip)
        return pool[0] if pool else ""

    def unlock(self, pid: str, why: str = "") -> tuple:
        prof = aiaccounts.get(self.sticky.db, pid)
        if prof is None:
            return False, "没有这个档案"
        aiaccounts.unlock(prof, why or "用户解锁")
        aiaccounts.save(self.sticky.db)
        ok2, note2 = self.apply("解锁")
        return True, ("" if ok2 else note2)

    # ── 出口画像 ───────────────────────────────────────
    def build_exitmap(self) -> tuple:
        if self.sticky.building:
            return False, "画像正在重建中"
        nodes = self.nodes()
        if not nodes:
            return False, "内核没起来或没有节点 —— 先导入订阅"
        group = str(self.settings.get("main_group") or configgen.GROUP_MAIN)

        def run() -> None:
            # 内核是独占资源：巡检、测速、切节点都要它。抢不到就排队等一两分钟，
            # 直接报「被占用」会让用户刚启动时点一次失败一次。
            deadline = time.time() + 120
            while self._work and time.time() < deadline:
                time.sleep(0.5)
            if self._work:
                self._notify("出口测绘放弃", "内核一直被其它任务占用，稍后重试")
                return
            self._work = True
            try:
                out = self.sticky.rebuild(nodes, group, force=True)
                if out.get("ok"):
                    self._notify("出口测绘完成",
                                 str(len((out.get("exitmap") or {}).get("exits") or {})) + " 个出口")
                    self.apply("画像")
                else:
                    self._notify("出口测绘失败", str(out.get("error") or ""))
            finally:
                self._work = False
                self._memo = (0.0, None)

        threading.Thread(target=run, name="moor-exitmap", daemon=True).start()
        return True, ""

    # ── 自洽 ───────────────────────────────────────────
    def consist(self, pid: str = "") -> dict:
        prof = aiaccounts.get(self.sticky.db, pid) if pid else None
        service = str((prof or {}).get("service") or "anthropic")
        loc = self._loc_of(prof) if prof else self.sticky.loc()
        try:
            return aiconsist.check(service, loc)
        except Exception as e:  # noqa: BLE001
            return {"items": [], "score": 0, "ok": True, "error": str(e)[:120]}

    def consist_apply(self, action: str, pid: str = "") -> tuple:
        prof = aiaccounts.get(self.sticky.db, pid) if pid else None
        loc = self._loc_of(prof) if prof else self.sticky.loc()
        ok, why = aiconsist.apply(action, loc)
        if ok:
            self._consist_cache.clear()
            self._memo = (0.0, None)
        return ok, why

    def _consist(self, svc: str, loc: str) -> dict:
        """自洽检查要读注册表、枚举字体，单个档案要一秒多；状态页每秒轮询不能每次重算。

        缓存 120 秒、按 (服务, 出口国) 分键 —— 换节点会换 loc，自然失效；
        对齐时区之后由 consist_apply 主动清空。
        """
        key = f"{svc}|{loc}"
        now = time.time()
        hit = self._consist_cache.get(key)
        if hit and now - hit[0] < 120:
            return hit[1]
        try:
            res = aiconsist.check(svc, loc)
        except Exception as e:  # noqa: BLE001
            log.warning("自洽检查失败（%s/%s）：%s", svc, loc, e)
            res = {"score": 0, "items": []}
        self._consist_cache[key] = (now, res)
        return res

    def _loc_of(self, prof: dict | None) -> str:
        if not prof:
            return self.sticky.loc()
        ip = str(prof.get("locked_ip") or "")
        return ai_exitmap.loc_of(self.sticky.exitmap(), ip) if ip else self.sticky.loc()

    # ── 设置 ───────────────────────────────────────────
    def set_view(self, view: str) -> tuple:
        if view not in ("simple", "pro"):
            return False, "view 只能是 simple / pro"
        self.settings.set(view=view)
        self._memo = (0.0, None)
        return True, ""

    def set_sticky(self, on: bool) -> tuple:
        self.settings.set(sticky=bool(on))
        self._memo = (0.0, None)
        return True, ""

    # ── 状态文档 ───────────────────────────────────────
    def state_view(self) -> dict:
        now = time.time()
        cached_at, cached = self._memo
        if cached is not None and now - cached_at < 1.2:
            return cached
        exitmap = self.sticky.exitmap()
        exit_ip = self.sticky.exit_ip()
        last = dict(self._last_exit or {})
        if exit_ip:
            last["ip"] = exit_ip
            loc = ai_exitmap.loc_of(exitmap, exit_ip)
            if loc:
                last["loc"] = loc
        exit_info = {
            "ip": str(last.get("ip") or ""),
            "loc": str(last.get("loc") or ""),
            "v6": ai_exitmap.is_v6(str(last.get("ip") or "")),
        }

        pools = []
        for ip, item in (exitmap or {}).get("exits", {}).items():
            nodes = list(item.get("nodes") or [])
            pools.append({"ip": ip, "loc": item.get("loc") or "", "count": len(nodes), "nodes": nodes})
        pools.sort(key=lambda x: (-int(x["count"]), str(x["ip"])))

        base = self.settings.port_base
        profiles = []
        for index, prof in enumerate(self.sticky.profiles()):
            ip = str(prof.get("locked_ip") or "")
            svc = str(prof.get("service") or "anthropic")
            loc = ai_exitmap.loc_of(exitmap, ip) if ip else ""
            consist = self._consist(svc, loc)
            profiles.append({
                "id": str(prof.get("id")),
                "name": str(prof.get("name") or prof.get("id")),
                "service": svc,
                "enabled": bool(prof.get("enabled", True)),
                "locked_ip": ip,
                "locked_at": prof.get("locked_at") or 0,
                "loc": loc,
                "pool": len(ai_exitmap.pool(exitmap, ip)) if ip else 0,
                "bind_node": str(prof.get("bind_node") or ""),
                "group": str(prof.get("bind_group") or aiaccounts.bind_group(str(prof.get("id")))),
                "port": base + index,
                "drift_30d": aiaccounts.drift_count(prof),
                "probe": dict(prof.get("last_probe") or {}),
                "consist": consist,
            })

        fresh = ai_exitmap.freshness(exitmap) if exitmap else {"age_s": None, "stale": True}
        state = {
            "version": VERSION,
            "sticky": bool(self.settings.get("sticky", True)),
            "view": str(self.settings.get("view") or "simple"),
            "kernel": {
                "running": bool(self.kernel.running()),
                "port": self.settings.mixed_port,
                "ui_port": int(self.settings.get("ui_port") or 7900),
            },
            "sub": {
                "url": str(self.settings.get("sub_url") or ""),
                "ua": str(self.settings.get("sub_ua") or ""),
                "nodes": len((self._sub or {}).get("proxies") or []),
            },
            "data_dir": str(paths.DATA),
            "exit": exit_info,
            "exitmap": {
                "exists": bool(exitmap),
                "built_at": (exitmap or {}).get("built_at") or 0,
                "exits": len((exitmap or {}).get("exits") or {}),
                "nodes_ok": (exitmap or {}).get("nodes_ok") or 0,
                "failed": len((exitmap or {}).get("failed") or {}),
                "v6_nodes": len(ai_exitmap.v6_nodes(exitmap)),
                "stale": bool(fresh.get("stale", True)),
                "age_s": fresh.get("age_s"),
                "building": bool(self.sticky.building),
                "progress": self.sticky.state().get("progress") or {},
            },
            "pools": pools[:40],
            "profiles": profiles,
            "notes": list(self._notes),
            "settings": {
                "mixed_port": self.settings.mixed_port,
                "controller_port": self.settings.controller_port,
                "port_base": base,
                "probe_interval": int(self.settings.get("probe_interval") or 600),
                "purity_floor": int(self.settings.get("purity_floor") or 60),
                "drift_alert": bool(self.settings.get("drift_alert", True)),
            },
            "fixed": list(getattr(self.settings, "fixed", []) or []),
        }
        # 记「算完」的时刻：状态页要读注册表和字体，算一次可能要两三秒，
        # 记开始时刻会让缓存刚写完就过期，前端每次轮询都重算。
        self._memo = (time.time(), state)
        return state


__all__ = ["App", "VERSION"]
