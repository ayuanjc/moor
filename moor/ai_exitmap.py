"""出口画像：把节点按「实际出口公网 IP」聚类。

为什么这件事必须独立于健康检查：遍历节点要让内核反复改 selector，任何同时在跑的
测速/验证任务都会把请求打到「正在切一半」的通道上，采样立刻变噪声 —— 实测过
55 个节点全部假失败，原因是 App 自己的「验证节点」在抢同一个 selector。所以
build() 要求调用方先进入独占状态（暂停后台验证/测速），并自己负责最后切回原节点。

代价：真机实测（101 节点订阅）约 6 分钟，均摊约 3.5 秒/节点 —— 切换稳定 0.35 秒，
剩下全是探测（TLS 握手 + 一个往返，而且必须经节点）；失败节点还要连试最多 3 个端点，
每个 6 秒超时。想优化就必须先知道钱花在哪：build() 把分项耗时记进 timing 段
（稳定多久、探测多久、几个请求、失败是哪一类、最慢的 5 个节点）。
频率是「订阅更新后 / 用户点重建 / 每天一次」，不是实时。

为什么用 cdn-cgi/trace 而不是 One-IP：一次纯文本请求同时给出 ip / loc / colo，
无鉴权、不涉及任何账号凭据、免费。它只回答「链路通不通 + 出口是谁」，至于
「AI 服务接不接受」是 aiprobe 的事 —— 两者不能混成一个分数，否则永远说不清
到底是节点坏了还是地区被拒。
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable, Iterable

import requests

from .paths import DATA

log = logging.getLogger("ai_exitmap")

VERSION = 1
EXITMAP = DATA / "ai_exitmap.json"

# 依次尝试：**AI 服务的 trace 排最前**。
# 真机实测（2026-11，cat.cn-ping.com 101 节点）：同一个节点对 claude.ai 与
# chatgpt.com 走 IPv6 出口、对 www.cloudflare.com 走 IPv4 出口，两个地址族是
# 两个不同的公网 IP（日本-IEPL 01 = v6 2602:faa8:… / v4 154.64.226.148）。
# 也就是说用 cloudflare 测出来的地址根本不是 Claude 记住的地址，画像会白做。
# 谁先答用谁，并且把用的是哪个端点记进 exits[ip]["source"]。
TRACE_URLS = (
    "https://claude.ai/cdn-cgi/trace",
    "https://chatgpt.com/cdn-cgi/trace",
    "https://www.cloudflare.com/cdn-cgi/trace",
)

# 服务 → trace 端点。要问「某个服务看到的出口是多少」时按这张表取。
SERVICE_TRACE = {
    "anthropic": "https://claude.ai/cdn-cgi/trace",
    "openai": "https://chatgpt.com/cdn-cgi/trace",
    "cloudflare": "https://www.cloudflare.com/cdn-cgi/trace",
}

# 切换 selector 后给内核的稳定时间。太短会读到上一个节点的出口，
# 这正是「同 IP 组里出现不该出现的节点」的成因。
SETTLE_S = 0.35


def parse_trace(text: str) -> dict[str, str]:
    """解析 cloudflare trace 的 key=value 文本。纯函数，便于测试。"""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        k, sep, v = line.partition("=")
        if not sep:
            continue
        k, v = k.strip(), v.strip()
        if k and v:
            out[k] = v
    return out


def _kind_of(exc: BaseException | None) -> str:
    """把一次探测失败归类 —— 画像慢在哪、坏在哪，全靠这个字段说清楚。

    timeout 是隧道在等（最贵，一个端点就能烧满 6 秒），conn 是本地混合端口或上游
    直接拒，tls 是握手被掐，http-4xx/5xx 是端点回绝（换端点有意义），empty 是通了
    但没给出 ip。分类只用于诊断，不参与任何判定。
    """
    if exc is None:
        return "empty"
    if isinstance(exc, requests.Timeout):
        return "timeout"
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls"
    if isinstance(exc, requests.ConnectionError):
        return "conn"
    return "error"


def trace_exit(port: int, timeout: float = 6.0, service: str = "",
               diag: dict[str, Any] | None = None) -> dict[str, str] | None:
    """经本地混合端口问一次出口。失败返回 None（这个节点本轮跳过）。

    service 给定时只问那一个端点（"anthropic" / "openai" / "cloudflare"），
    用来取「这个服务眼里的出口」；留空则按 TRACE_URLS 依次试。

    diag 传入一个 dict 时会把这次探测的实际代价填进去（attempts / ms / kind /
    source）：调用方想统计就必须看得到「试了几个端点、花了多久、怎么失败的」。
    """
    proxies = {"http": f"http://127.0.0.1:{port}",
               "https": f"http://127.0.0.1:{port}"}
    urls = (SERVICE_TRACE[service],) if service in SERVICE_TRACE else TRACE_URLS
    started = time.time()
    attempts = 0
    kind = ""
    for url in urls:
        attempts += 1
        try:
            with requests.Session() as s:
                s.trust_env = False
                r = s.get(url, timeout=timeout, proxies=proxies)
                if r.status_code != 200:
                    kind = "http-%d" % r.status_code
                    continue
                d = parse_trace(r.text)
                if d.get("ip"):
                    d["source"] = url
                    if diag is not None:
                        diag.update(attempts=attempts, kind="ok", source=url,
                                    ms=int((time.time() - started) * 1000))
                    return d
                kind = "empty"
                continue
        except Exception as e:  # noqa: BLE001
            kind = _kind_of(e)
            log.debug("trace %s 失败: %s", url, e)
            continue
    if diag is not None:
        diag.update(attempts=attempts, kind=kind or "empty",
                    ms=int((time.time() - started) * 1000))
    return None


# 主出口对账不能走 AI 域名：档案给某个服务分了锁，那个域名是被 AND 规则挑走的，
# 量到的是分锁出口而不是主出口。这三个端点只回一行纯文本 IP，谁的规则都不沾。
NEUTRAL_TRACE = (
    "https://api.ipify.org",
    "https://ipv4.icanhazip.com",
    "https://ifconfig.me/ip",
)

_IP_CHARS = re.compile(r"^[0-9a-fA-F:.]{3,45}$")


def looks_like_ip(text: str) -> bool:
    """纯文本 IP 判断：ipify 这类端点回的是裸地址，不是 key=value。"""
    t = (text or "").strip()
    if not t:
        return False
    t = t.splitlines()[0].strip()
    if not _IP_CHARS.match(t):
        return False
    if t.count(".") == 3:
        return all(part.isdigit() and int(part) <= 255 for part in t.split("."))
    return t.count(":") >= 2


def trace_neutral(port: int, timeout: float = 6.0,
                  diag: dict[str, Any] | None = None) -> dict[str, str] | None:
    """经本地端口问一次「别人眼里这个端口是谁」—— 只用中性端点。

    为什么不能直接复用 trace_exit：一个档案可以给 claude.ai 单独分锁，那个域名
    走的是分锁子组。拿它去对账主出口，分锁一生效就会被误报成「出口漂移」。所以
    主出口用中性域名量，服务出口用 trace_exit(service=...) 单独量，两件事分开。
    """
    proxies = {"http": f"http://127.0.0.1:{port}",
               "https": f"http://127.0.0.1:{port}"}
    started = time.time()
    attempts = 0
    kind = ""
    for url in NEUTRAL_TRACE:
        attempts += 1
        try:
            with requests.Session() as s:
                s.trust_env = False
                r = s.get(url, timeout=timeout, proxies=proxies)
                if r.status_code != 200:
                    kind = "http-%d" % r.status_code
                    continue
                if looks_like_ip(r.text):
                    ip = r.text.strip().splitlines()[0].strip()
                    if diag is not None:
                        diag.update(attempts=attempts, kind="ok", source=url,
                                    ms=int((time.time() - started) * 1000))
                    return {"ip": ip, "source": url}
                kind = "empty"
                continue
        except Exception as e:  # noqa: BLE001
            kind = _kind_of(e)
            log.debug("neutral trace %s 失败: %s", url, e)
            continue
    if diag is not None:
        diag.update(attempts=attempts, kind=kind or "empty",
                    ms=int((time.time() - started) * 1000))
    return None


def _confirm_switch(api: Any, group: str, name: str, settle: float) -> None:
    """等到 selector 真的指向 name，最多等 settle 秒。

    ``PUT /proxies/<组>`` 是同步的，但「切完了」这件事只有组里的 `now` 说了算。
    盲等 0.35 秒 × 100 个节点是十几秒白等（实测占整轮 12%），能问就用问代替等；
    问不到（假 api、组名写错、内核在忙）就退回盲等，行为与过去一致。
    """
    if settle <= 0:
        return
    cur = getattr(api, "current", None)
    if not callable(cur):
        time.sleep(settle)
        return
    deadline = time.time() + settle
    delay = 0.01
    while True:
        try:
            got = cur(group)
        except Exception:  # noqa: BLE001 - 问不到就当确认不了，别让画像挂掉
            time.sleep(max(0.0, deadline - time.time()))
            return
        if got == name:
            return
        left = deadline - time.time()
        if left <= 0:
            log.debug("切到 %s 之后 %ss 仍没确认（now=%r），照常探测", name, settle, got)
            return
        time.sleep(min(delay, left))
        delay = min(delay * 2, 0.05)


def build(nodes: Iterable[str], api: Any, port: int, *, group: str,
          budget_s: int = 300, probe: Callable[[], dict[str, str] | None] | None = None,
          settle: float = SETTLE_S,
          on_progress: Callable[[int, int, str, str], None] | None = None) -> dict[str, Any]:
    """逐个节点测出口并聚类。

    group 是真正承载节点的 selector（通常是主策略组「🚀节点选择」）——
    api.select 的签名是 select(group, name)，漏了组名切不动任何东西。

    probe / settle 可注入：测试里换成假探针，零网络、零等待。
    settle 是「等切换生效」的上限，不是固定睡眠：api 能报 `now` 时用确认代替盲等。
    """
    nodes = [str(n) for n in nodes]
    count = len(nodes)
    # diag 每条节点清空一次：注入的假探针不填，它就一直是空的，统计自动归零。
    diag: dict[str, Any] = {}
    probe = probe or (lambda: trace_exit(port, diag=diag))
    started = time.time()
    exits: dict[str, dict[str, Any]] = {}
    node_map: dict[str, str] = {}
    failed: dict[str, str] = {}
    settle_ms = 0
    probe_ms = 0
    requests_n = 0
    per_node: list[tuple[int, str]] = []
    fail_kinds: dict[str, int] = {}

    done = 0
    for i, name in enumerate(nodes):
        if budget_s and time.time() - started > budget_s:
            for rest in nodes[i:]:
                failed[rest] = "超预算未测"
            log.warning("出口画像超出 %ss 预算，剩余 %d 个节点未测", budget_s, len(nodes) - i)
            break
        t_node = time.time()
        try:
            api.select(group, name)
        except Exception as e:  # noqa: BLE001
            failed[name] = f"切换失败: {e}"
            done += 1
            per_node.append((int((time.time() - t_node) * 1000), name))
            if on_progress:
                on_progress(done, count, name, "switch-failed")
            continue
        if settle:
            t_settle = time.time()
            _confirm_switch(api, group, name, settle)
            settle_ms += int((time.time() - t_settle) * 1000)
        diag.clear()
        t_probe = time.time()
        info = probe()
        probe_ms += int((time.time() - t_probe) * 1000)
        requests_n += int(diag.get("attempts") or 0)
        done += 1
        per_node.append((int((time.time() - t_node) * 1000), name))
        if not info or not info.get("ip"):
            kind = str(diag.get("kind") or "no-exit")
            fail_kinds[kind] = fail_kinds.get(kind, 0) + 1
            failed[name] = "出口不可测"
            if on_progress:
                on_progress(done, count, name, "no-exit")
            continue

        ip = str(info["ip"])
        ent = exits.get(ip)
        if ent is None:
            ent = exits[ip] = {
                "ip": ip,
                "loc": str(info.get("loc") or "").upper(),
                "colo": str(info.get("colo") or "").upper(),
                "source": str(info.get("source") or ""),
                "nodes": [],
            }
        ent["nodes"].append(name)
        node_map[name] = ip
        if on_progress:
            on_progress(done, len(nodes), name, ip)

    total_ms = int((time.time() - started) * 1000)
    timing = {
        "total_ms": total_ms,
        "settle_ms": settle_ms,
        "probe_ms": probe_ms,
        "avg_probe_ms": int(probe_ms / count) if count else 0,
        "avg_node_ms": int(total_ms / count) if count else 0,
        "requests": requests_n,
        "fail_kinds": fail_kinds,
        "slowest": [[n, ms] for ms, n in sorted(per_node, reverse=True)[:5]],
    }
    log.info("画像 %d 节点用了 %.1f 秒（均 %d ms/节点）：稳定 %d ms、探测 %d ms / %d 次请求%s",
             count, total_ms / 1000.0, timing["avg_node_ms"], settle_ms, probe_ms,
             requests_n, ("；失败 " + str(fail_kinds)) if fail_kinds else "")
    return {
        "version": VERSION,
        "built_at": int(time.time()),
        "duration_ms": total_ms,
        "group": group,
        "nodes_total": count,
        "nodes_ok": len(node_map),
        "exits": exits,
        "node_map": node_map,
        "failed": failed,
        "timing": timing,
    }


def is_v6(ip: str) -> bool:
    """出口地址是不是 IPv6。

    为什么单独判：服务端看的不只是 IP 值，还有地址族 —— 同一个隧道从 v4 换成
    v6，多数风控会当成「另一台设备」，比换一个好 IP 还糟。
    """
    return ":" in (ip or "")


def v6_nodes(exitmap: dict[str, Any] | None) -> list[str]:
    """画像里出口是 IPv6 的节点名（真机实测 55 个节点里有 3 个）。"""
    out: list[str] = []
    exits = (exitmap or {}).get("exits") or {}
    for ip, info in exits.items():
        if is_v6(ip):
            out.extend(list((info or {}).get("nodes") or []))
    return out


def pool(exitmap: dict[str, Any] | None, ip: str) -> list[str]:
    """某个出口 IP 下的全部节点 —— 「同 IP 热切」的候选池。"""
    if not exitmap or not ip:
        return []
    ent = (exitmap.get("exits") or {}).get(ip) or {}
    return [str(n) for n in (ent.get("nodes") or [])]


def ip_of(exitmap: dict[str, Any] | None, node: str) -> str:
    """节点对应的出口 IP；画像里没有就是空串（未知，不等于不匹配）。"""
    if not exitmap:
        return ""
    return str((exitmap.get("node_map") or {}).get(node) or "")


def loc_of(exitmap: dict[str, Any] | None, ip: str) -> str:
    if not exitmap or not ip:
        return ""
    return str(((exitmap.get("exits") or {}).get(ip) or {}).get("loc") or "")


def rank_pool(exitmap: dict[str, Any] | None, ip: str,
              delays: dict[str, Any] | None = None,
              current: str = "") -> list[str]:
    """把同 IP 的节点排成「先用谁」：当前节点优先，其次延迟低的。

    为什么要 current 优先：热切的目的只是换一条链路，出口 IP 不变；能不动就不动，
    因为每次切换都会短暂地让 mihomo 重建连接，正在跑的流会断一下。
    """
    names = pool(exitmap, ip)
    d = delays or {}

    def key(n: str) -> tuple[int, int, str]:
        ms = d.get(n)
        return (0 if n == current else 1,
                int(ms) if isinstance(ms, (int, float)) and ms > 0 else 10 ** 6,
                n)

    return sorted(names, key=key)


def freshness(exitmap: dict[str, Any] | None, ttl_s: int = 86400) -> dict[str, Any]:
    """画像新旧。UI 要能说清「这张表是几小时前的」，否则用户会拿过期数据做决定。"""
    if not exitmap or not exitmap.get("built_at"):
        return {"ok": False, "age_s": None, "stale": True, "built_at": None}
    age = int(time.time()) - int(exitmap["built_at"])
    return {"ok": True, "age_s": age, "stale": age > ttl_s,
            "built_at": int(exitmap["built_at"])}


def load() -> dict[str, Any] | None:
    try:
        with open(EXITMAP, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not d.get("exits"):
        return None
    return d


def save(exitmap: dict[str, Any]) -> str:
    EXITMAP.parent.mkdir(parents=True, exist_ok=True)
    tmp = EXITMAP.with_name(EXITMAP.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(exitmap, f, ensure_ascii=False, indent=2)
    tmp.replace(EXITMAP)
    log.info("出口画像已保存：%d 个出口 / %d 个节点",
             len(exitmap.get("exits") or {}), exitmap.get("nodes_ok") or 0)
    return str(EXITMAP)
