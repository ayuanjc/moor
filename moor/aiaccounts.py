"""AI 档案：一个账号 ↔ 一个出口 IP。

核心不变量：locked_ip 一旦设定，任何自动流程都不改它。换出口必须是人的显式动作
（unlock）—— 对服务端来说换出口就等于换了一个人，自动化越"聪明"越容易把账号送进
验证码。所以这里所有函数都是「要么维持这个 IP，要么明确失败并说清原因」。

另一个不变量：拿不到出口 IP（画像没覆盖某节点）时**不当作不匹配**。宁可放行并提示
重建画像，也不能因为数据缺失把用户锁死在原地 —— 但每一次放行都要能说清为什么。
"""
from __future__ import annotations

import datetime
import json
import logging
import re
import time
from typing import Any, Callable

from . import ai_exitmap
from .paths import DATA

log = logging.getLogger("aiaccounts")

VERSION = 1
ACCOUNTS = DATA / "ai_accounts.json"

SERVICES = ("openai", "anthropic", "google-gemini", "xai", "perplexity",
            "cursor", "custom")
SERVICE_LABEL = {
    "openai": "OpenAI / ChatGPT",
    "anthropic": "Anthropic / Claude",
    "google-gemini": "Google Gemini",
    "xai": "xAI / Grok",
    "perplexity": "Perplexity",
    "cursor": "Cursor",
    "custom": "自定义",
}
MAX_PROFILES = 32
DRIFT_KEEP = 200      # 30 天曲线的原料：只留 20 条会连一天里的两次都装不下
DRIFT_SHOW = 20       # 发给界面的条数（界面只展示最近这些）
_GROUP_PREFIX = "AI-"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def bind_group(pid: str) -> str:
    """档案对应的 mihomo select 组名。名字里只放 slug，中文名留给 UI。"""
    return _GROUP_PREFIX + str(pid)


def blank(pid: str, service: str = "openai", name: str = "") -> dict[str, Any]:
    svc = service if service in SERVICES else "custom"
    return {
        "id": str(pid),
        "name": name or SERVICE_LABEL.get(svc, svc),
        "service": svc,
        "enabled": True,
        "locked_ip": "",
        "locked_at": None,
        "service_locks": {},
        "bind_group": bind_group(pid),
        "bind_node": "",
        "ip_pool": [],
        "purity_floor": 60,
        "region_allow": [],
        "region_deny": [],
        "tz_follow": True,
        "launcher": "",
        "last_probe": {},
        "last_exit_ip": "",
        "last_exit_at": None,
        "drift_log": [],
    }


def validate(p: dict[str, Any]) -> tuple[bool, str]:
    pid = str(p.get("id") or "")
    if not _SLUG.match(pid):
        return False, "id 只能是小写字母/数字/_/-，1-32 位（例子：claude-code）"
    if p.get("service") not in SERVICES:
        return False, f"service 必须是 {', '.join(SERVICES)} 之一"
    floor = p.get("purity_floor", 60)
    if not isinstance(floor, (int, float)) or not 0 <= float(floor) <= 100:
        return False, "purity_floor 要在 0-100 之间"
    ip = str(p.get("locked_ip") or "")
    if ip and not _ip_ok(ip):
        return False, f"locked_ip 不是合法 IP：{ip}"
    locks = p.get("service_locks", {})
    if locks and not isinstance(locks, dict):
        return False, "service_locks 必须是 {服务名: IP} 的对象"
    if isinstance(locks, dict):
        for name, addr in locks.items():
            if str(name) not in SERVICES:
                return False, f"service_locks 里的 {name} 不是已知服务（{', '.join(SERVICES)}）"
            addr = str(addr or "")
            if addr and not _ip_ok(addr):
                return False, f"service_locks[{name}] 不是合法 IP：{addr}"
    return True, ""


def _ip_ok(ip: str) -> bool:
    """只做形状校验，不查归属。v4 四段、v6 含冒号即通过。"""
    if ":" in ip:
        return all(c in "0123456789abcdefABCDEF:." for c in ip) and ip.count(":") >= 2
    parts = ip.split(".")
    return len(parts) == 4 and all(x.isdigit() and 0 <= int(x) <= 255 for x in parts)


# ——— 存储 ———

def _empty() -> dict[str, Any]:
    return {"version": VERSION, "profiles": []}


def load() -> dict[str, Any]:
    try:
        with open(ACCOUNTS, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return _empty()
    if not isinstance(d, dict):
        return _empty()
    d.setdefault("version", VERSION)
    profs = d.get("profiles")
    d["profiles"] = [p for p in profs if isinstance(p, dict)] if isinstance(profs, list) else []
    for p in d["profiles"]:
        # 老文件可能缺字段（升级路径），补齐但不改已有值
        for k, v in blank(str(p.get("id") or "x"), str(p.get("service") or "custom")).items():
            p.setdefault(k, v)
        p["bind_group"] = bind_group(str(p.get("id") or ""))
    return d


def save(db: dict[str, Any]) -> str:
    ACCOUNTS.parent.mkdir(parents=True, exist_ok=True)
    tmp = ACCOUNTS.with_name(ACCOUNTS.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    tmp.replace(ACCOUNTS)
    return str(ACCOUNTS)


def get(db: dict[str, Any], pid: str) -> dict[str, Any] | None:
    for p in db.get("profiles") or []:
        if str(p.get("id")) == str(pid):
            return p
    return None


def upsert(db: dict[str, Any], patch: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
    """新增或局部更新。**不会因为 patch 里带了 locked_ip 就改锁**：
    锁只能从 lock()/unlock() 走，避免一次编辑顺手把锚点换了。"""
    pid = str(patch.get("id") or "")
    cur = get(db, pid)
    if cur is None:
        if len(db.get("profiles") or []) >= MAX_PROFILES:
            return False, f"档案数量上限 {MAX_PROFILES} 个", None
        cur = blank(pid, str(patch.get("service") or "openai"),
                    str(patch.get("name") or ""))
        db.setdefault("profiles", []).append(cur)
    for k in ("name", "service", "enabled", "purity_floor", "region_allow",
              "region_deny", "tz_follow", "launcher"):
        if k in patch:
            cur[k] = patch[k]
    cur["bind_group"] = bind_group(pid)
    ok, why = validate(cur)
    if not ok:
        return False, why, None
    save(db)
    return True, "", cur


# ——— 本地端口 ———

def _port_ok(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535


def port_plan(profiles: list, base: int, reserved: Any = ()) -> dict[str, int]:
    """每个档案一个固定的本地端口：{档案 id: 端口}，0 = 发不出端口。

    端口是用户填进工具里的东西（HTTPS_PROXY），一旦发出去就不能再动：
    - 档案上已经存了合法、不冲突的 ``port`` 就原样保留；
    - 其余按档案顺序补「base 起最小的空闲端口」；
    - 停用的档案、池子暂时为空的档案也占着自己的端口 —— 以前按「建出了组的档案」
      重新编号，前面一个档案停用，后面所有档案的端口都会错一格，用户的工具就悄悄
      连到了别的账号的出口上。
    reserved 是不能占的端口（混合端口、控制端口、界面端口）。
    """
    taken = {int(x) for x in reserved if _port_ok(x)}
    plan: dict[str, int] = {}
    for p in profiles or []:
        pid = str(p.get("id") or "")
        port = p.get("port")
        if pid and pid not in plan and _port_ok(port) and port not in taken:
            plan[pid] = int(port)
            taken.add(int(port))
    nxt = int(base)
    for p in profiles or []:
        pid = str(p.get("id") or "")
        if not pid or pid in plan:
            continue
        while nxt in taken and nxt <= 65535:
            nxt += 1
        if not _port_ok(nxt):
            plan[pid] = 0
            continue
        plan[pid] = nxt
        taken.add(nxt)
    return plan


def ensure_ports(db: dict[str, Any], base: int, reserved: Any = ()) -> bool:
    """把 port_plan 的结果写回档案（调用方负责 save）。返回是否有改动。"""
    profiles = db.get("profiles") or []
    plan = port_plan(profiles, base, reserved)
    changed = False
    for p in profiles:
        want = plan.get(str(p.get("id") or ""), 0)
        if want and p.get("port") != want:
            p["port"] = want
            changed = True
    return changed


def remove(db: dict[str, Any], pid: str) -> tuple[bool, str]:
    before = len(db.get("profiles") or [])
    db["profiles"] = [p for p in db.get("profiles") or [] if str(p.get("id")) != str(pid)]
    if len(db["profiles"]) == before:
        return False, "没有这个档案"
    save(db)
    return True, ""


# ——— IP 锁 ———

def lock(p: dict[str, Any], ip: str, ts: int | None = None) -> tuple[bool, str]:
    """把档案锚到某个出口 IP。ip 为空时从最近一次观测的出口取。"""
    ip = str(ip or p.get("last_exit_ip") or "")
    if not _ip_ok(ip):
        return False, "要先知道出口 IP 才能锁：先重建出口画像，或在有流量的情况下等一轮探测"
    if p.get("locked_ip") and p["locked_ip"] != ip:
        return False, f"已经锁在 {p['locked_ip']}，要改请先解锁"
    p["locked_ip"] = ip
    p["locked_at"] = int(ts or time.time())
    return True, ""


def unlock(p: dict[str, Any], reason: str = "") -> tuple[bool, str]:
    """显式解锁。**这是唯一允许改 locked_ip 的入口**，调用方必须是人。"""
    if not p.get("locked_ip"):
        return False, "这个档案还没锁定"
    log.warning("档案 %s 解锁换出口：%s（%s）", p.get("id"), p["locked_ip"],
                reason or "用户操作")
    p["drift_log"] = (p.get("drift_log") or [])[-DRIFT_KEEP:]
    p["drift_log"].append({"ts": int(time.time()), "from": p["locked_ip"],
                           "to": "", "node": p.get("bind_node") or "",
                           "why": "解锁 " + (reason or "用户操作")})
    p["locked_ip"] = ""
    p["locked_at"] = None
    p["bind_node"] = ""
    p["ip_pool"] = []
    return True, ""


def service_locks(p: dict[str, Any]) -> dict[str, str]:
    """档案上的「按服务分锁」。空/坏值一律当没有 —— 配置生成那边靠这个判断要不要拆组。"""
    locks = p.get("service_locks")
    if not isinstance(locks, dict):
        return {}
    return {str(k): str(v) for k, v in locks.items() if str(v or "")}


def service_lock(p: dict[str, Any], service: str) -> str:
    return service_locks(p).get(str(service or ""), "")


def set_service_lock(p: dict[str, Any], service: str, ip: str,
                     ts: int | None = None) -> tuple[bool, str]:
    """把**某一个服务**单独锚到另一个出口，其余服务仍走主锁。

    这是「一个账号里的 Claude 和 ChatGPT 想走不同出口」的解法：不改主锁，
    只在同一个 listener 端口上按域名分流（见 configgen 的 AND + IN-PORT 规则）。
    """
    svc = str(service or "")
    if svc not in SERVICES:
        return False, f"service 必须是 {', '.join(SERVICES)} 之一"
    ip = str(ip or p.get("last_exit_ip") or "")
    if not _ip_ok(ip):
        return False, "要先知道出口 IP 才能锁：先重建出口画像，或在有流量的情况下等一轮探测"
    locks = p.get("service_locks")
    if not isinstance(locks, dict):
        locks = p["service_locks"] = {}
    old = str(locks.get(svc) or "")
    if old and old != ip:
        return False, (f"{SERVICE_LABEL.get(svc, svc)} 已经单独锁在 {old}，"
                       f"要改请先解除这一项")
    locks[svc] = ip
    if str(p.get("locked_ip") or "") == ip:
        log.info("档案 %s 的 %s 分锁到 %s（与主锁同一个出口，等于没拆）",
                 p.get("id"), svc, ip)
    else:
        log.info("档案 %s 的 %s 单独锁到 %s（主锁 %s）", p.get("id"), svc, ip,
                 p.get("locked_ip") or "未锁")
    return True, ""


def clear_service_lock(p: dict[str, Any], service: str,
                       reason: str = "") -> tuple[bool, str]:
    """解除单个服务的分锁。主锁一个字都不动，其余分锁也不动。"""
    svc = str(service or "")
    if svc not in SERVICES:
        return False, f"service 必须是 {', '.join(SERVICES)} 之一"
    locks = p.get("service_locks")
    ip = str(locks.get(svc) or "") if isinstance(locks, dict) else ""
    if not ip:
        return False, f"{SERVICE_LABEL.get(svc, svc)} 没有单独锁定"
    locks.pop(svc, None)
    if not locks:
        p["service_locks"] = {}
    log.warning("档案 %s 解除 %s 分锁：%s（%s）", p.get("id"), svc, ip,
                reason or "用户操作")
    log_w = p.setdefault("drift_log", [])
    log_w.append({"ts": int(time.time()), "from": ip, "to": "", "node": "",
                  "why": "解除分锁 " + svc + "：" + (reason or "用户操作")})
    del log_w[:-DRIFT_KEEP]
    return True, ""


def refresh_pool(p: dict[str, Any], exitmap: dict[str, Any] | None) -> list[str]:
    """按 locked_ip 重算可用节点池。锁没设定时池子就是空的。"""
    want = str(p.get("locked_ip") or "")
    p["ip_pool"] = ai_exitmap.pool(exitmap, want) if want else []
    if want and not p["ip_pool"]:
        log.warning("档案 %s 锁在 %s，但画像里没有这个出口的节点（机场可能换了落地机）",
                    p.get("id"), want)
    return p["ip_pool"]


def assign_node(p: dict[str, Any], node: str,
                exitmap: dict[str, Any] | None) -> tuple[bool, str]:
    """切节点前的粘性校验（P0-4）。

    返回 (是否允许, 说明)。未锁 → 全放行；锁定 → 只允许同 IP；
    画像里查不到这个节点 → 放行但提示（未知不等于不匹配）。
    """
    want = str(p.get("locked_ip") or "")
    if not want:
        got = ai_exitmap.ip_of(exitmap, node)
        if ai_exitmap.is_v6(got):
            return True, (f"{node} 的出口是 IPv6（{got}）：地址族和服务端记住的 IPv4 "
                          f"不是同一类，锁定前建议换 IPv4 出口的节点")
        return True, ""
    got = ai_exitmap.ip_of(exitmap, node)
    if not got:
        return True, f"节点 {node} 不在出口画像里，无法确认出口是否仍是 {want}；建议重建画像"
    if got != want:
        return False, (f"{node} 的出口是 {got}，档案锁在 {want} —— 换过去等于换了个 IP，"
                       f"服务端会当成新设备。真要用它请先「解锁换出口」")
    return True, ""


def heal_same_ip(p: dict[str, Any], exitmap: dict[str, Any] | None,
                 alive: Callable[[str], bool],
                 select: Callable[[str], None]) -> dict[str, Any]:
    """当前节点死了 → 在同一个出口 IP 的兄弟节点里换一个（P0-5）。

    这是「粘性 vs 可用性」的解法：机场一台落地机常挂多个入口，换入口不换 IP，
    服务端眼里什么都没发生。整组都死时才需要人决定要不要解锁换 IP。
    """
    want = str(p.get("locked_ip") or "")
    if not want:
        return {"healed": False, "reason": "unlocked"}
    cur = str(p.get("bind_node") or "")
    cands = [n for n in ai_exitmap.pool(exitmap, want) if n != cur]
    if not cands:
        return {"healed": False, "reason": "no-sibling"}
    for n in cands:
        if alive(n):
            select(n)
            p["bind_node"] = n
            log.info("同 IP 热切：%s → %s（出口 %s 不变）", cur or "(无)", n, want)
            return {"healed": True, "from": cur, "node": n, "ip": want}
    return {"healed": False, "reason": "pool-dead"}


# ——— 漂移 ———

def note_exit(p: dict[str, Any], ip: str, ts: int | None = None) -> dict[str, Any] | None:
    """记一次实际观测到的出口。与 locked_ip 不符就返回一条告警（P0-6）。"""
    ip = str(ip or "")
    if not ip:
        return None
    ts = int(ts or time.time())
    prev = str(p.get("last_exit_ip") or "")
    p["last_exit_ip"] = ip
    p["last_exit_at"] = ts
    want = str(p.get("locked_ip") or "")
    if not want or ip == want:
        return None
    # 同一次漂移只记一次。之前是「和锁定值比」，于是出口一直没回来时每轮巡检
    # （几分钟一次）都记一条：一夜之间 144 条，「漂移 144 次」其实是 1 次。
    # 现在改成「和上一次观测比」—— 出口真的变了才算新事件。
    if ip == prev:
        return None
    ent = {"ts": ts, "from": prev or want, "to": ip,
           "node": str(p.get("bind_node") or ""), "locked": want}
    log_w = p.setdefault("drift_log", [])
    log_w.append(ent)
    del log_w[:-DRIFT_KEEP]
    log.warning("档案 %s 出口漂移：%s → %s（节点 %s），锁定的是 %s",
                p.get("id"), prev or want, ip, ent["node"] or "?", want)
    return ent


def _ts_of(ent: dict[str, Any]) -> int:
    """时间戳容错：手改过 / 旧版本写进去的 "昨天"、null、[] 一律当 0，绝不抛。"""
    try:
        return int(ent.get("ts") or 0)
    except (TypeError, ValueError):
        return 0


def drift_count(p: dict[str, Any], days: int = 30) -> int:
    """近 N 天漂移次数 —— 简单视图里「IP 变没变」那个数字。"""
    since = int(time.time()) - days * 86400
    n = 0
    for e in (p.get("drift_log") or []):
        # 历史文件里可能混进 None / 字符串（手改过、旧版本写过）：一条脏数据
        # 不能让整份 state 抛异常 —— 那在界面上就是白屏
        if not isinstance(e, dict) or _drift_kind(e) != "drift":
            continue
        if _ts_of(e) >= since:
            n += 1
    return n


def _drift_kind(ent: dict[str, Any]) -> str:
    """把一条记录归成 漂移 / 解锁 / 分锁 三类 —— 界面按类别决定怎么显示。"""
    why = str(ent.get("why") or "")
    if why.startswith("解锁"):
        return "unlock"
    if why.startswith("解除分锁"):
        return "svc"
    if not str(ent.get("to") or ""):
        return "unlock"
    return "drift"


def drift_entries(p: dict[str, Any], limit: int = DRIFT_SHOW) -> list[dict[str, Any]]:
    """最近的漂移记录，**最新在前**。坏条目跳过，不让一条脏数据拖垮整页。"""
    rows = [e for e in (p.get("drift_log") or []) if isinstance(e, dict)]
    out: list[dict[str, Any]] = []
    for e in rows[-max(1, int(limit)):]:
        out.append({
            "ts": _ts_of(e),
            "from": str(e.get("from") or ""),
            "to": str(e.get("to") or ""),
            "node": str(e.get("node") or ""),
            "why": str(e.get("why") or ""),
            "kind": _drift_kind(e),
        })
    out.reverse()
    return out


def drift_hist(p: dict[str, Any], days: int = 30,
               now: int | None = None) -> list[dict[str, Any]]:
    """按本地日历切成 N 天，从旧到新。解锁/解分锁不算漂移 —— 那是人按的。

    分桶用**日历日期**（date - timedelta），不是「epoch 减 86400」：后者在跨夏令时
    的那一天会错一小时，而 time.mktime 在 Windows 上遇到 1970 附近的时刻会直接
    OverflowError —— 一条脏时间戳不该让整份 state 抛出去变成白屏。
    """
    days = max(1, min(90, int(days)))
    now = int(now or time.time())
    try:
        lt = time.localtime(now)
        today = datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    except (OverflowError, OSError, ValueError):
        return []
    buckets: list[dict[str, Any]] = []
    for i in range(days - 1, -1, -1):
        day = today - datetime.timedelta(days=i)
        buckets.append({"date": day.isoformat(),
                        "label": day.strftime("%m-%d"), "n": 0})
    index = {b["date"]: b for b in buckets}
    for e in (p.get("drift_log") or []):
        if not isinstance(e, dict) or _drift_kind(e) != "drift":
            continue
        ts = _ts_of(e)
        if not ts:
            continue
        try:
            lt_e = time.localtime(ts)
            key = datetime.date(lt_e.tm_year, lt_e.tm_mon, lt_e.tm_mday).isoformat()
        except (OverflowError, OSError, ValueError):
            continue
        if key in index:
            index[key]["n"] += 1
    return buckets


def drift_total(p: dict[str, Any], days: int = 30, now: int | None = None) -> int:
    """曲线上的总数（与 drift_count 同口径，但走同一份分桶，界面不自己算）。"""
    return sum(b["n"] for b in drift_hist(p, days, now))

def summary(p: dict[str, Any]) -> dict[str, Any]:
    """给 UI 的一行结论。UI 不该自己推导这些。"""
    want = str(p.get("locked_ip") or "")
    states = {k: str((v or {}).get("state") or "")
              for k, v in (p.get("last_probe") or {}).items()}
    from . import aiprobe
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "service": p.get("service"),
        "service_label": SERVICE_LABEL.get(str(p.get("service")), ""),
        "enabled": bool(p.get("enabled", True)),
        "locked": bool(want),
        "locked_ip": want,
        "locked_at": p.get("locked_at"),
        "bind_group": bind_group(str(p.get("id") or "")),
        "bind_node": p.get("bind_node") or "",
        "pool_size": len(p.get("ip_pool") or []),
        "pool": list(p.get("ip_pool") or []),
        "exit_ip": p.get("last_exit_ip") or "",
        "drift_30d": drift_count(p),
        "probe": states,
        "probe_worst": aiprobe.worst(states) if states else "",
        "probe_ready": aiprobe.ready(states) if states else False,
    }
