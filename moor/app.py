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

from . import (ai_exitmap, aiaccounts, aiconsist, autostart, configgen, launch, logger, paths,
               purity, sticky as sticky_mod, subscription, update)
from .api import ApiError, MihomoAPI
from .kernel import Kernel
from .settings import Settings

log = logging.getLogger("app")

VERSION = "0.4.3"

# mihomo /proxies 里 group 与节点混在一起，只能按 type 区分
GROUP_TYPES = {"Selector", "URLTest", "Fallback", "LoadBalance", "Relay",
               "Direct", "Reject", "Compatible", "Pass"}


# 前端 applyTheme 只认这三个值；别的值到了界面上就是 auto。
THEMES = ("auto", "light", "dark")
# 界面语言：auto = 跟着浏览器；zh / en 是用户自己按下的键。
LANGS = ("auto", "zh", "en")


def progress_of(done: int, total: int, started: float, now: float | None = None) -> dict:
    """把「第几个 / 共几个 / 从什么时候开始」换算成界面要的那四个数。

    进度条最怕的是「条在动但不知道还要多久」，所以除百分比外还给出已经花掉的秒数
    和按当前速度估算的剩余秒数。估算只用已经观测到的平均耗时，没有样本就报 0，
    界面显示「算不出」而不是编一个数字。
    """
    now = time.time() if now is None else float(now)
    total = max(0, int(total or 0))
    done = max(0, int(done or 0))
    if total:
        done = min(done, total)
    elapsed = int(max(0.0, now - started)) if started else 0
    percent = int(round(done * 100.0 / total)) if total else 0
    eta = 0
    if done > 0 and total > done and elapsed > 0:
        eta = int(round(elapsed / float(done) * (total - done)))
    return {"done": done, "total": total, "percent": percent,
            "elapsed_s": elapsed, "eta_s": eta}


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
            notify=self._notify, busy=lambda: self._work,
            ports=self._listener_ports)
        self.ui_notify = None       # run.py 装好托盘后指向 Tray.notify
        self.quit_hook = None       # run.py 装好界面服务后指向 httpd.shutdown
        self.ui_focus = None        # run.py 有原生窗口时指向 Window.show
        self._lock = threading.RLock()
        # 内核独占：_work 是给别人看的标志，_work_lock 才是真正的椅子。
        # 以前是「先看 _work 再等，然后 _work = True」，两步之间没有原子性，
        # 两个线程同时通过检查就会一起跑画像，互相打断（55 个节点全假失败那次）。
        self._work = False
        self._work_lock = threading.Lock()
        self._cfg: dict | None = None      # 最近一次写盘的配置，端口/组都从这里读
        # 档案 id → 最后一次在它端口上见到连接的时刻。/connections 是瞬时的，用户
        # 一闲下来就是 0，界面却写「还没接上」，所以要记时间。按 id 而不是按端口记：
        # 端口是 id 派生的，反过来不成立。后台巡检每轮采样一次（窗口关着、只留托盘
        # 时也在记），隔一阵写进档案的 last_used_at，重启也不忘。
        self._port_seen: dict[str, float] = {}
        self._port_seen_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_exit: dict = {}
        self._notes: list = []
        self._memo: tuple = (0.0, None)
        self._consist_cache: dict = {}
        self._sub = subscription.load_cache()
        self._purity_running = False
        self._purity_progress: tuple = (0, 0, "")
        self._purity_last: dict = {}
        self._purity_started = 0.0
        self._purity_error = ""
        # 画像的开始时间与上一次失败原因：进度条要靠它算剩余时间，失败要说得出来
        self._build_started = 0.0
        self._build_error = ""
        self._build_error_at = 0
        # 更新：_update 是最近一次检查的结果，_update_running 防止连点
        self._update: dict = {}
        self._update_running = False
        self._update_note = ""
        self.started_at = int(time.time())
        self._ensure_ports()
        self._seed_seen()
        self._upgrade_access()

    # 「上次见到流量」写进档案的最小间隔：每 20 秒一轮巡检都写盘没必要，
    # 界面上显示的是「几分钟前 / 几小时前」，十分钟的精度足够
    SEEN_PERSIST_S = 600

    def _seed_seen(self) -> None:
        """启动时从档案恢复「上次见到流量」：重启不该让已经接好的账号变回「没接上」。"""
        with self._port_seen_lock:
            for prof in self.sticky.profiles():
                try:
                    ts = float(prof.get("last_used_at") or 0)
                except (TypeError, ValueError):
                    ts = 0.0
                if ts > 0:
                    self._port_seen[str(prof.get("id") or "")] = ts

    def _sample_ports(self, persist: bool = False) -> dict:
        """读一次各端口的连接数，更新「上次见到流量」，返回 {端口: 连接数}。

        persist=True 只给后台巡检线程用：写档案库只从一个线程写，
        界面线程（state_view）只更新内存，避免两个线程同时写 accounts.json。
        """
        usage = self.port_usage()
        if not usage:
            return usage
        now = time.time()
        ports = configgen.profile_ports(self.sticky.profiles(), self.settings)
        dirty = False
        with self._port_seen_lock:
            for prof in self.sticky.profiles():
                pid = str(prof.get("id") or "")
                if not usage.get(ports.get(pid, 0), 0):
                    continue
                self._port_seen[pid] = now
                if persist:
                    try:
                        last = float(prof.get("last_used_at") or 0)
                    except (TypeError, ValueError):
                        last = 0.0
                    if now - last >= self.SEEN_PERSIST_S:
                        prof["last_used_at"] = int(now)
                        dirty = True
        if dirty:
            try:
                aiaccounts.save(self.sticky.db)
            except Exception as e:  # noqa: BLE001 - 写不进去只影响重启后的显示
                log.warning("「上次见到流量」写不进档案库：%s", e)
        return usage

    def _upgrade_access(self) -> None:
        """升级对账：旧版按显示名起的浏览器目录改名成按 id 的、旧脚本就地重写。

        0.3.3 / 0.4.0 的用户升上来不该丢登录，桌面上的旧快捷方式也不该继续漏 WebRTC。
        失败只写日志：这件事做不成不影响 Moor 本身。
        """
        try:
            profiles = self.sticky.profiles()
            launch.migrate_profile_dirs(profiles)
            exitmap = self.sticky.exitmap()
            launch.upgrade_scripts(
                profiles, configgen.profile_ports(profiles, self.settings),
                lambda ip: ai_exitmap.loc_of(exitmap, ip))
        except Exception as e:  # noqa: BLE001
            log.warning("升级接入目录/脚本没做完：%s", e)

    def _ensure_ports(self) -> None:
        """把每个档案的本地端口写进档案库：端口发出去之后不再随档案增删而移动。"""
        db = self.sticky.db
        try:
            if aiaccounts.ensure_ports(db, self.settings.port_base,
                                       configgen.reserved_ports(self.settings)):
                aiaccounts.save(db)
        except Exception as e:  # noqa: BLE001 - 写不进去不影响本次运行，端口照算
            log.warning("档案端口写不进档案库：%s", e)

    def _listener_ports(self) -> dict:
        """档案 id → 真正在监听的本地端口。

        停用的档案、池子被门槛滤空的档案都不生成 listener —— 那个端口上没有人
        听，量出来的东西不是这个档案的。宁可标成「量不到」，也不要拿别人的出口
        去对账。
        """
        try:
            plan = configgen.profile_ports(self.sticky.profiles(), self.settings)
        except Exception as e:  # noqa: BLE001
            log.warning("算不出档案端口：%s", e)
            return {}
        cfg = self._cfg if isinstance(self._cfg, dict) else None
        live: set[str] | None = None
        if cfg:
            live = set()
            for item in cfg.get("listeners") or []:
                name = str((item or {}).get("name") or "")
                if name.startswith("ai-"):
                    live.add(name[3:])
        out: dict[str, int] = {}
        for pid, port in (plan or {}).items():
            try:
                value = int(port or 0)
            except (TypeError, ValueError):
                continue
            if value <= 0:
                continue
            if live is not None and str(pid) not in live:
                continue
            out[str(pid)] = value
        return out

    def _claim_work(self, timeout: float = 120.0) -> bool:
        """抢「内核独占」这把椅子。抢到就返回 True，超时返回 False。"""
        deadline = time.time() + timeout
        while True:
            if self._work_lock.acquire(blocking=False):
                self._work = True
                return True
            if time.time() >= deadline:
                return False
            time.sleep(0.5)

    def _release_work(self) -> None:
        self._work = False
        try:
            self._work_lock.release()
        except RuntimeError:  # noqa: BLE001 - 没拿着就放，说明有人重复调用
            pass

    # ── 生命周期 ───────────────────────────────────────
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        # 对一次账：意图开着但项没了 / exe 被挪了路径变了，都在这里修
        ok, why = autostart.sync(bool(self.settings.get("autostart")))
        if not ok:
            log.warning("开机自启对账失败：%s", why)
        self._thread = threading.Thread(target=self._loop, name="moor-main", daemon=True)
        self._thread.start()
        # 更新检查是「顺手看一眼」：一天最多一次，失败只写日志，不打扰人
        if bool(self.settings.get("update_check", True)):
            try:
                self.check_update()
            except Exception as e:  # noqa: BLE001
                log.info("启动时检查更新没做成：%s", e)
        log.info("Moor %s 启动，数据目录 %s", VERSION, paths.DATA)

    def stop(self) -> None:
        self._stop.set()
        try:
            self.kernel.stop()
        except Exception as e:  # noqa: BLE001
            log.warning("停止内核失败: %s", e)

    def menu_status(self) -> str:
        """托盘菜单的副标题：一眼看出内核在不在、有几个账号系泊了。"""
        try:
            view = self.state_view()
        except Exception as e:  # noqa: BLE001
            log.info("取菜单状态失败：%s", e)
            return ""
        kernel = view.get("kernel") or {}
        profs = view.get("profiles") or []
        parts = ["内核" + ("运行中" if kernel.get("running") else "未运行")]
        if profs:
            locked = sum(1 for p in profs if p.get("locked_ip"))
            parts.append("%d 个账号 · %d 个已系泊" % (len(profs), locked))
        ip = str(view.get("exit") or "")
        if ip:
            parts.append(ip)
        return " · ".join(parts)

    def request_quit(self) -> None:
        """退出请求统一走这里：托盘菜单和 POST /api/quit 都关界面服务，主线程收尾。"""
        hook = self.quit_hook
        if hook is None:
            log.info("没有退出钩子（被当库调用？），忽略这条退出请求")
            return
        threading.Thread(target=hook, name="moor-quit-req", daemon=True).start()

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
            # 每轮（最多 20 秒）看一眼各端口有没有流量：窗口关着时界面不轮询，
            # 只靠 state_view 记的话，用了一天再打开还是「没接上」
            try:
                self._sample_ports(persist=True)
            except Exception as e:  # noqa: BLE001
                log.debug("采样端口流量失败：%s", e)
            # 节奏由 Sticky 决定：探针 BAD 之后它把到期时间压到 retry_interval
            # （默认 30 秒），全好则是一个 probe_interval。这里只负责别睡过头。
            self._stop.wait(min(20.0, max(2.0, self.sticky.next_check_in())))

    def _notify(self, title: str, msg: str = "") -> None:
        text = (title + "：" + msg) if msg else title
        log.info("通知 %s", text)
        with self._lock:
            self._notes.append({"at": int(time.time()), "text": text})
            self._notes = self._notes[-20:]
        # 气泡放锁外面发：那是跨进程调用，不该占着状态锁
        cb = self.ui_notify
        if cb is not None:
            try:
                cb(title, msg)
            except Exception as e:  # noqa: BLE001
                log.warning("托盘气泡失败: %s", e)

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
        # 内存里有节点就用内存的：导入刚成功、缓存文件却写不进去（只读目录、
        # 杀软锁文件）时，不该反过来告诉用户「还没有订阅」。
        if (self._sub or {}).get("proxies"):
            sub = self._sub
        else:
            sub = subscription.load_cache()
            if not sub.get("proxies"):
                return False, "还没有订阅：先去设置里填订阅地址"
            self._sub = sub
        self._ensure_ports()
        cfg = self._build()
        target = configgen.write(cfg)
        self._cfg = cfg      # 端口表/监听器以真正写下去的那份为准
        if self.kernel.running():
            try:
                self.api.reload(str(target))
            except ApiError as e:
                return False, "配置写好了但内核没接受：" + str(e)[:160]
        log.info("配置已生效%s：%d 个节点，%d 个档案", ("（" + why + "）") if why else "",
                 len(cfg.get("proxies") or []), len(self.sticky.profiles()))
        self._memo = (0.0, None)
        return True, ""

    def import_sub(self, url: str, ua: str = "", fallbacks=None) -> tuple:
        """导入订阅：主地址先试，不通就按顺序试备用。

        fallbacks=None 表示「沿用已存的备用列表」（老前端不带这个字段时别把它清空），
        fallbacks=[] 才是「明确清空」。sub_url 只记用户填的主地址。
        """
        primary = str(url or "").strip()
        if not primary:
            return False, "订阅地址是空的"
        if fallbacks is None:
            extra = subscription.clean_urls(self.settings.get("sub_fallbacks") or [])
        else:
            extra = subscription.clean_urls(fallbacks)
        use_ua = str(ua or "").strip() or str(self.settings.get("sub_ua") or "clash.meta")
        try:
            sub, used, _errors = subscription.try_sources([primary] + extra, use_ua)
        except subscription.SubscriptionError as e:
            return False, str(e)
        except Exception as e:  # noqa: BLE001
            return False, "下载失败：" + str(e)[:160]
        self._sub = sub
        nodes = str(len(sub.get("proxies") or []))
        self.settings.set(sub_url=primary, sub_ua=sub.get("_ua") or "",
                          sub_fallbacks=extra, sub_used=used)
        if used != primary:
            self._notify("主订阅不通，已换备用",
                         (subscription.safe_host(used) or "备用地址") + " · " + nodes + " 个节点")
            log.warning("主订阅不可用，本次由备用订阅提供：%s", subscription.safe_host(used))
        else:
            self._notify("订阅已导入", nodes + " 个节点")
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

    def lock(self, pid: str, ip: str = "", service: str = "") -> tuple:
        prof = aiaccounts.get(self.sticky.db, pid)
        if prof is None:
            return False, "没有这个档案"
        target = ip.strip() or self.sticky.exit_ip() or str(self._last_exit.get("ip") or "")
        if not target:
            return False, "还不知道当前出口 —— 先建一次出口画像"
        if service:
            # 分锁只改 service_locks，主锁、绑定节点、选中的节点全都不动
            ok, why = aiaccounts.set_service_lock(prof, service, target)
            if not ok:
                return False, why
            aiaccounts.save(self.sticky.db)
            ok2, note2 = self.apply("服务分锁")
            return True, ("" if ok2 else note2)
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

    def unlock(self, pid: str, why: str = "", service: str = "") -> tuple:
        prof = aiaccounts.get(self.sticky.db, pid)
        if prof is None:
            return False, "没有这个档案"
        if service:
            ok, why2 = aiaccounts.clear_service_lock(prof, service, why or "用户解除")
            if not ok:
                return False, why2
            aiaccounts.save(self.sticky.db)
            ok2, note2 = self.apply("解除分锁")
            return True, ("" if ok2 else note2)
        aiaccounts.unlock(prof, why or "用户解锁")
        aiaccounts.save(self.sticky.db)
        ok2, note2 = self.apply("解锁")
        return True, ("" if ok2 else note2)

    # ── 出口画像 ───────────────────────────────────────
    def build_exitmap(self) -> tuple:
        """起一轮测绘。真正干活的是 _build_exitmap_run()。

        门口的几条检查都是「点了才知道不行」的事：与其让用户等 120 秒抢锁再失败，
        不如当场说清楚缺什么。
        """
        if self.sticky.building:
            return False, "画像正在重建中 —— 等这一轮跑完再点"
        if not paths.MIHOMO.exists():
            return False, "找不到内核（bin/ 里没有 mihomo）—— 安装包不完整，重新解压一次"
        nodes = self.nodes()
        if not nodes:
            return False, "内核没起来或没有节点 —— 先导入订阅"
        group = str(self.settings.get("main_group") or configgen.GROUP_MAIN)
        self._build_started = time.time()
        self._build_error = ""
        threading.Thread(target=self._build_exitmap_run, args=(nodes, group),
                         name="moor-exitmap", daemon=True).start()
        return True, ""

    def _build_exitmap_run(self, nodes: list, group: str) -> None:
        """测绘的全部过程，从抢锁到写配置。单独一个方法方便测试直接调。"""
        claimed = False
        try:
            # 内核是独占资源：巡检、测速、切节点都要它。抢不到就排队等一两分钟，
            # 直接报「被占用」会让用户刚启动时点一次失败一次。
            claimed = self._claim_work(120.0)
            if not claimed:
                self._build_error = "内核一直被其它任务占用，稍后重试"
                self._build_error_at = int(time.time())
                self._notify("出口测绘放弃", self._build_error)
                return
            out = self.sticky.rebuild(nodes, group, force=True)
            if out.get("ok"):
                self._notify("出口测绘完成",
                             str(len((out.get("exitmap") or {}).get("exits") or {})) + " 个出口")
                # 画像一出来就顺手量纯净度：它是直连查的，不占内核也不占 busylock，
                # 顺手做掉，用户就不用再记着点一次按钮（门槛才有数据可用）。
                res = self._measure_purity_sync()
                if res.get("scored"):
                    self._notify("出口纯净度已更新", str(res["scored"]) + " 个出口")
                self.apply("画像")
            else:
                self._build_error = str(out.get("error") or "未知原因")
                self._build_error_at = int(time.time())
                self._notify("出口测绘失败", self._build_error)
        finally:
            if claimed:
                self._release_work()
            self._build_started = 0.0
            self._memo = (0.0, None)

    # ── 出口纯净度 ─────────────────────────────────────
    def measure_purity(self, force: bool = False, ips: list | None = None) -> tuple:
        """量出口纯净度（直连查，不占内核），量完重新生成配置。

        ips 为空 = 测画像里的全部出口；给了就只测这几个（详情页「测一下」用），
        但必须是画像里的出口 —— 凭空一个 IP 测出来的分数没有节点能对应上。
        """
        if self._purity_running:
            return False, "纯净度正在测，等这一轮跑完"
        exits = (self.sticky.exitmap() or {}).get("exits") or {}
        if not exits:
            return False, "还没有出口画像 —— 先建一次画像，再测纯净度"
        wanted = [str(x) for x in (ips or []) if str(x or "").strip()]
        if wanted:
            missing = [x for x in wanted if x not in exits]
            if missing:
                return False, missing[0] + " 不在画像里 —— 先重建画像"

        def run() -> None:
            res = self._measure_purity_sync(force=force, ips=wanted or None)
            if res.get("scored"):
                self._notify("出口纯净度已更新", str(res["scored"]) + " 个出口")
            elif res.get("ips"):
                self._notify("出口纯净度没测到", "数据源没回话，门槛这一轮按放行处理")
            self.apply("纯净度")

        self._purity_started = time.time()
        self._purity_running = True
        threading.Thread(target=run, name="moor-purity", daemon=True).start()
        return True, ""

    def _measure_purity_sync(self, force: bool = False, ips: list | None = None) -> dict:
        every = [str(ip) for ip in ((self.sticky.exitmap() or {}).get("exits") or {})]
        ips = [ip for ip in (ips or every) if ip in every] or every
        self._purity_running = True
        self._purity_error = ""
        if not self._purity_started:
            self._purity_started = time.time()
        try:
            out = purity.measure(ips, force=force, on_progress=self._purity_tick)
        except Exception as e:  # noqa: BLE001
            log.warning("纯净度测量失败: %s", e)
            self._purity_error = str(e)[:120]
            out = {"ips": len(ips), "scored": 0, "reused": 0,
                   "failed": {ip: str(e)[:80] for ip in ips}, "ms": 0}
        finally:
            self._purity_running = False
            self._purity_progress = (0, 0, "")
            self._purity_started = 0.0
            self._memo = (0.0, None)
        self._purity_last = {"at": int(time.time()), "ips": int(out.get("ips") or 0),
                             "scored": int(out.get("scored") or 0),
                             "reused": int(out.get("reused") or 0),
                             "failed": len(out.get("failed") or {}),
                             "ms": int(out.get("ms") or 0)}
        return out

    def _purity_tick(self, done: int, total: int, ip: str) -> None:
        self._purity_progress = (done, total, ip)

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

    def _tz_note(self, svc: str, loc: str) -> str:
        """接入前的一句提醒：浏览器窗口的时区取自系统，改不了。

        Windows 上 TZ 环境变量对 Chrome 无效（本机实测：TZ=Asia/Tokyo 启动，
        JS 里读到的仍是 Asia/Shanghai），所以「出口在美国、系统时区在中国」这种组合，
        站点一行 JS 就能看出来。这里只提醒、不阻断 —— 用户可能就想这么用。
        """
        if not loc:
            return "这个 IP 还没测到地区，脚本里的时区按 UTC 写 —— 先跑一遍画像"
        try:
            res = self._consist(svc, loc)
        except Exception as e:  # noqa: BLE001
            log.warning("时区检查失败（%s/%s）：%s", svc, loc, e)
            return ""
        for it in res.get("items") or []:
            if it.get("key") == "tz" and it.get("level") in ("warn", "block"):
                return str(it.get("title") or "系统时区与出口不一致") + "；浏览器时区跟系统走 —— 点「对齐系统时区」"
        return ""

    # ── 设置 ───────────────────────────────────────────
    def set_view(self, view: str) -> tuple:
        if view not in ("simple", "pro"):
            return False, "view 只能是 simple / pro"
        self.settings.set(view=view)
        self._memo = (0.0, None)
        return True, ""

    def current_theme(self) -> str:
        value = str(self.settings.get("theme") or "").strip().lower()
        return value if value in THEMES else "auto"

    def set_theme(self, theme: str) -> tuple:
        """外观只影响界面，不碰内核；但 state 是整份缓存（1.2 秒），必须让缓存失效。"""
        value = str(theme or "").strip().lower()
        if value not in THEMES:
            return False, "theme 只能是 auto / light / dark"
        self.settings.set(theme=value)
        # 不清这份缓存，写接口回的 state 还是旧主题，界面会立刻被拽回去
        self._memo = (0.0, None)
        return True, ""

    def current_lang(self) -> str:
        value = str(self.settings.get("lang") or "").strip().lower()
        return value if value in LANGS else "auto"

    def set_lang(self, lang: str) -> tuple:
        """语言和外观一样只影响界面；同样要让 state 整份缓存失效。"""
        value = str(lang or "").strip().lower()
        if value not in LANGS:
            return False, "lang 只能是 auto / zh / en"
        self.settings.set(lang=value)
        self._memo = (0.0, None)
        return True, ""

    def set_sticky(self, on: bool) -> tuple:
        self.settings.set(sticky=bool(on))
        self._memo = (0.0, None)
        return True, ""

    def set_autostart(self, on: bool) -> tuple:
        """先改正实际状态，成功了才改意图 —— 反过来会留下「界面说开着」的谎。"""
        want = bool(on)
        if want and not autostart.supported():
            return False, "开机自启只在 Windows 上支持"
        ok, why = autostart.sync(want)
        if not ok:
            return False, why
        self.settings.set(autostart=want)
        self._memo = (0.0, None)
        log.info("开机自启%s", "已开" if want else "已关")
        return True, ("开机后自动启动，静默不弹界面" if want else "已取消开机自启")

    # ── 状态文档 ───────────────────────────────────────
    # ── 更新 ────────────────────────────────────────────────
    def update_state(self) -> dict:
        """state 里 update 那块：界面只读这一份，不自己拼。"""
        cur = dict(self._update or {})
        asset = cur.get("asset") or {}
        return {
            "current": VERSION,
            "latest": str(cur.get("latest") or self.settings.get("update_latest") or ""),
            "available": bool(cur.get("available")),
            "page": str(cur.get("page") or update.PAGE),
            "asset": str(asset.get("name") or ""),
            "asset_size": int(asset.get("size") or 0),
            "checked_at": int(cur.get("checked_at") or self.settings.get("update_checked_at") or 0),
            "checking": bool(self._update_running),
            # 能不能自己换掉自己：只有 Windows 打包版能
            "can_apply": bool(asset) and update.can_self_update(),
            "auto": bool(self.settings.get("update_check", True)),
            "error": str(cur.get("error") or ""),
            "note": self._update_note,
        }

    def check_update(self, force: bool = False) -> tuple:
        """问一次 GitHub。force=False 时一天最多一次（启动时用）。"""
        if self._update_running:
            return False, "正在检查更新 —— 等这一轮跑完"
        if not force:
            last = int(self.settings.get("update_checked_at") or 0)
            if last and time.time() - last < 86400 and str(self._update.get("latest") or ""):
                return False, "今天已经查过了"
        self._update_running = True
        self._memo = (0.0, None)
        threading.Thread(target=self._check_update_run, args=(bool(force),),
                         name="moor-update", daemon=True).start()
        return True, "正在检查更新"

    def _check_update_run(self, force: bool) -> None:
        try:
            res = update.check(current=VERSION)
            self._update = res
            try:
                self.settings.set(update_checked_at=int(res.get("checked_at") or time.time()),
                                  update_latest=str(res.get("latest") or ""))
            except Exception as e:  # noqa: BLE001
                log.warning("记更新状态失败：%s", e)
            if res.get("available"):
                self._notify("有新版本 v" + str(res.get("latest")),
                             "设置 → 关于，点「下载并更新」" if update.can_self_update()
                             else "设置 → 关于，点「去下载」")
            elif res.get("ok") and force:
                self._notify("已经是最新版本", "v" + VERSION)
            elif force and res.get("error"):
                self._notify("检查更新失败", str(res.get("error")))
        except Exception as e:  # noqa: BLE001
            log.warning("检查更新出错：%s", e)
            self._update = {"ok": False, "current": VERSION, "error": str(e)[:120],
                            "checked_at": int(time.time())}
        finally:
            self._update_running = False
            self._memo = (0.0, None)

    def apply_update(self) -> tuple:
        """下载安装包并安排替换。只有 Windows 打包版能真的换掉自己。"""
        asset = (self._update or {}).get("asset") or {}
        if not asset:
            return False, "先检查更新 —— 确认有新版再下载"
        if self._update_running:
            return False, "正在检查更新 —— 等这一轮跑完"
        self._update_note = "正在下载更新包…"
        self._memo = (0.0, None)
        try:
            zip_path = update.download(asset, paths.DATA / "updates")
        except Exception as e:  # noqa: BLE001
            self._update_note = "下载失败：" + str(e)[:80]
            return False, self._update_note
        if not update.can_self_update():
            update.open_page(str((self._update or {}).get("page") or update.PAGE))
            self._update_note = "源码运行 / 非 Windows：已打开下载页，覆盖后重启即可"
            return False, self._update_note
        ok, note = update.apply(zip_path, paths.ROOT)
        self._update_note = note
        if ok:
            # 先把这句话送回界面，再退出：0.8 秒够界面把 toast 画出来
            threading.Timer(0.8, self.request_quit).start()
        return ok, note

    # ——— 接入：把账号端口接到浏览器 / 命令行工具上 ———

    def port_usage(self) -> dict[int, int]:
        """每个本地端口上现在有几条连接（内核 /connections 的 inboundPort）。

        这个数字是「到底用没用上」的唯一硬证据：锁好出口只说明配置就绪，
        端口上没有连接就说明浏览器/工具其实还在直连。
        """
        try:
            data = self.api.connections()
        except Exception as e:  # noqa: BLE001 - 内核没起就是「不知道」
            log.debug("读连接失败：%s", e)
            return {}
        out: dict[int, int] = {}
        for item in (data.get("connections") or []):
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            try:
                port = int(meta.get("inboundPort") or 0)
            except (TypeError, ValueError):
                port = 0
            if port:
                out[port] = out.get(port, 0) + 1
        return out

    def access_info(self) -> dict:
        kind, exe = launch.find_browser()
        return {"browser": kind, "browser_path": exe, "launchers": str(launch.LAUNCH_DIR)}

    def reveal(self, what: str = "launchers") -> tuple:
        """在文件管理器里打开脚本目录：用户问「脚本到底在哪」时不用解释路径。"""
        target = launch.BROWSER_DIR if str(what or "") == "browser" else launch.LAUNCH_DIR
        if launch.open_folder(target):
            return True, f"已打开：{target}"
        return False, f"打不开文件管理器 —— 目录是 {target}"

    def access(self, pid: str, kind: str = "browser") -> tuple:
        """给这个账号生成接入脚本；kind=browser 时顺便把浏览器拉起来。"""
        prof = None
        for item in self.sticky.profiles():
            if str(item.get("id")) == str(pid):
                prof = item
                break
        if prof is None:
            return False, "找不到这个账号"
        if not str(prof.get("locked_ip") or ""):
            # 没有出口就没有路由规则，端口上不知道该往哪走 —— 接上了也是错的
            return False, "这个账号还没锁定 IP —— 先锁一个出口，接入才有意义"
        port = configgen.profile_ports(self.sticky.profiles(), self.settings).get(str(pid), 0)
        if not port:
            return False, "这个账号还没有本地端口 —— 先锁一个出口"
        # 目录与文件名一律用 id：显示名能改、能重名、能是纯符号
        key = str(prof.get("id") or "account")
        kind = str(kind or "browser").strip().lower()
        loc = self._loc_of(prof)
        tz = self._tz_note(str(prof.get("service") or "anthropic"), loc)
        tail = f"（{tz}）" if tz else ""
        if kind == "browser":
            bkind, exe = launch.find_browser()
            if not exe:
                return False, "没找到 Chrome / Edge —— 装一个 Chromium 系浏览器，或设 MOOR_BROWSER_PATH 指过去"
            # 同名账号当年共用旧目录、迁移没搬的，这里要回退到旧目录，否则一开就掉登录
            profile_dir = launch.profile_dir_for(key, str(prof.get("name") or ""))
            script = launch.browser_script(bkind, exe, port, profile_dir)
            launched = launch.open_now(exe, launch.browser_args(port, profile_dir))
            if launched:
                return True, f"已用 {bkind} 打开这个账号的专用窗口（端口 {port}，配置目录独立）{tail}"
            return True, f"快捷方式已生成：{script}（双击也能开）{tail}"
        if kind in ("claude", "codex"):
            ok, res = launch.tool_script(kind, loc, port, key)
            if not ok:
                return False, res
            return True, f"{kind} 启动脚本：{res}{tail}"
        return False, "kind 只能是 browser / claude / codex"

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

        recs = purity.load()
        floor = int(self.settings.get("purity_floor") or 60)
        pools = []
        unknown_exits = 0
        for ip, item in (exitmap or {}).get("exits", {}).items():
            nodes = list(item.get("nodes") or [])
            pv = purity.verdict(ip, floor, recs.get(ip))
            if not pv["known"]:
                unknown_exits += 1
            rec = recs.get(ip) or {}
            pools.append({"ip": ip, "loc": item.get("loc") or "",
                          "colo": item.get("colo") or "", "count": len(nodes), "nodes": nodes,
                          "purity": {"known": pv["known"], "score": pv["score"],
                                     "grade": pv["grade"], "ok": pv["ok"],
                                     # 详细地址：IP 本身不说明落地在哪，这几项才说明
                                     "cc": str(rec.get("cc") or ""),
                                     "country": str(rec.get("country") or ""),
                                     "city": str(rec.get("city") or ""),
                                     "org": str(rec.get("org") or ""),
                                     "asn": rec.get("asn") or "",
                                     "tags": list(rec.get("tags") or [])[:5],
                                     "at": int(rec.get("ts") or 0)}})
        pools.sort(key=lambda x: (-int(x["count"]), str(x["ip"])))
        purity_sum = purity.summary(floor, recs)
        purity_sum["exits"] = len(pools)
        purity_sum["unknown"] = unknown_exits

        base = self.settings.port_base
        # 和 configgen._assign_ports 同一份计算：界面上显示的端口就是 listener 的端口
        ports = configgen.profile_ports(self.sticky.profiles(), self.settings)
        # 端口上有没有连接：界面据此区分「锁好了但还没用上」和「真的在用」
        usage = self._sample_ports()
        with self._port_seen_lock:
            seen = dict(self._port_seen)
        profiles = []
        for prof in self.sticky.profiles():
            _pid = str(prof.get("id") or "")
            _pport = ports.get(_pid, 0)
            ip = str(prof.get("locked_ip") or "")
            svc = str(prof.get("service") or "anthropic")
            loc = ai_exitmap.loc_of(exitmap, ip) if ip else ""
            consist = self._consist(svc, loc)
            # 未锁定档案在配置里拿到的是「全部节点」（见 configgen._profile_groups），
            # 状态页也要按同一口径算，否则界面会显示池子 0 个而组里其实有节点。
            if ip:
                pool_nodes = ai_exitmap.pool(exitmap, ip)
            else:
                pool_nodes = [str(n) for item in ((exitmap or {}).get("exits") or {}).values()
                              for n in (item.get("nodes") or [])]
            my_floor = prof.get("purity_floor")
            try:
                my_floor = int(my_floor) if isinstance(my_floor, (int, float)) else floor
            except (TypeError, ValueError):
                my_floor = floor
            gate = (purity.filter_pool(pool_nodes, exitmap, my_floor, recs=recs)
                    if pool_nodes else {"pool": [], "dropped": [], "unknown": 0,
                                        "emptied": False, "floor": my_floor})
            profiles.append({
                "id": str(prof.get("id")),
                "name": str(prof.get("name") or prof.get("id")),
                "service": svc,
                "enabled": bool(prof.get("enabled", True)),
                "locked_ip": ip,
                "locked_at": prof.get("locked_at") or 0,
                "loc": loc,
                "pool": len(pool_nodes),
                "pool_kept": len(gate["pool"]),
                "pool_gate": {"floor": gate["floor"],
                              "dropped": [[n, i, s] for n, i, s in gate["dropped"]],
                              "unknown": gate["unknown"],
                              "emptied": bool(gate["emptied"])},
                "service_locks": aiaccounts.service_locks(prof),
                "service_pools": {svc: len(ai_exitmap.pool(exitmap, sip))
                                  for svc, sip in aiaccounts.service_locks(prof).items()},
                "bind_node": str(prof.get("bind_node") or ""),
                "group": str(prof.get("bind_group") or aiaccounts.bind_group(str(prof.get("id")))),
                "port": _pport,
                "in_use": usage.get(_pport, 0),
                # 上一次在端口上见到流量是多久以前（秒）；None = 从来没见到过。
                # 有这个数，界面才分得清「这条路没接上」和「接上了但这会儿闲着」。
                "in_use_ago": (max(0, int(now - seen[_pid])) if _pid in seen else None),
                "drift_30d": aiaccounts.drift_count(prof),
                # 曲线和清单都在后端算好：界面只画，不自己推导时间与分桶
                "drift_hist": aiaccounts.drift_hist(prof),
                "drift_log": aiaccounts.drift_entries(prof),
                "probe": dict(prof.get("last_probe") or {}),
                "consist": consist,
            })

        fresh = ai_exitmap.freshness(exitmap) if exitmap else {"age_s": None, "stale": True}
        # 进度：sticky 只报「第几个/共几个」，换算成百分比与剩余时间在界面侧才看得懂
        prog = dict(self.sticky.state().get("progress") or {})
        prog.update(progress_of(prog.get("done"), prog.get("total"), self._build_started))
        pure_prog = {"done": self._purity_progress[0],
                     "total": self._purity_progress[1],
                     "ip": self._purity_progress[2]}
        pure_prog.update(progress_of(pure_prog["done"], pure_prog["total"], self._purity_started))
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
                "fallbacks": [str(u) for u in (self.settings.get("sub_fallbacks") or [])],
                "used": str(self.settings.get("sub_used") or ""),
                "fallback_used": bool(self.settings.get("sub_used"))
                and str(self.settings.get("sub_used")) != str(self.settings.get("sub_url") or ""),
            },
            "data_dir": str(paths.DATA),
            "services": dict(aiaccounts.SERVICE_LABEL),
            "autostart": autostart.state(bool(self.settings.get("autostart"))),
            "exit": exit_info,
            "exitmap": {
                "exists": bool(exitmap),
                "built_at": (exitmap or {}).get("built_at") or 0,
                "exits": len((exitmap or {}).get("exits") or {}),
                "nodes_ok": (exitmap or {}).get("nodes_ok") or 0,
                "failed": len((exitmap or {}).get("failed") or {}),
                "v6_nodes": len(ai_exitmap.v6_nodes(exitmap)),
                "duration_ms": int((exitmap or {}).get("duration_ms") or 0),
                "avg_probe_ms": int(((exitmap or {}).get("timing") or {}).get("avg_probe_ms") or 0),
                "stale": bool(fresh.get("stale", True)),
                "age_s": fresh.get("age_s"),
                "building": bool(self.sticky.building),
                "progress": prog,
                # 上一次为什么失败：界面不用猜，也不用去翻 app.log
                "last_error": self._build_error,
                "last_error_at": self._build_error_at,
            },
            "pools": pools[:40],
            "purity": {
                "scored": purity_sum["scored"],
                "avg": purity_sum["avg"],
                "floor": floor,
                "below": purity_sum["below"],
                "unknown": unknown_exits,
                "exits": purity_sum["exits"],
                "measured_at": purity_sum["measured_at"],
                "age_s": purity_sum["age_s"],
                "measuring": bool(self._purity_running),
                "progress": pure_prog,
                "error": self._purity_error,
                "last": dict(self._purity_last),
            },
            "profiles": profiles,
            "next_probe_s": int(self.sticky.next_check_in()),
            "update": self.update_state(),
            "access": self.access_info(),
            "notes": list(self._notes),
            "settings": {
                "mixed_port": self.settings.mixed_port,
                "controller_port": self.settings.controller_port,
                "port_base": base,
                "probe_interval": int(self.settings.get("probe_interval") or 600),
                "retry_interval": self.sticky.retry_interval(),
                "purity_floor": int(self.settings.get("purity_floor") or 60),
                "drift_alert": bool(self.settings.get("drift_alert", True)),
                # 手改 settings.json 写成 purple 也只会变成 auto：界面只认三个值
                "theme": self.current_theme(),
                "lang": self.current_lang(),
            },
            "fixed": list(getattr(self.settings, "fixed", []) or []),
        }
        # 记「算完」的时刻：状态页要读注册表和字体，算一次可能要两三秒，
        # 记开始时刻会让缓存刚写完就过期，前端每次轮询都重算。
        self._memo = (time.time(), state)
        return state


__all__ = ["App", "VERSION", "progress_of"]
