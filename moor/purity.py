"""出口纯净度：一个出口 IP 在公开画像服务眼里像不像「一个普通住宅用户」。

为什么 Moor 需要它：Moor 的池子是按出口 IP 聚的 —— 一个池子里几十个节点共用
一个地址，那个地址干不干净，决定了池子里所有账号在服务端眼里的样子。机房段、
被标成 VPN/代理/Tor、被滥用过的段，第一次请求就会被要求过挑战页。

数据源只有一个：ip.net.coffee（One-IP 的 trust_score + 一组布尔标记）。
两条实测结论决定了这个模块的形状：
  1. 它**只能直连** —— 走本地代理会稳定 SSL EOF。
  2. 所以查询不经过内核、不占 busy 锁：画像跑完顺手就能查完，不需要抢独占。

一条与 aiaccounts.py 同源的规矩：**不认识就放行**。缓存里没有这个 IP、或者
查询失败，一律当「未知」放行并把原因说出来 —— 数据缺失不该把用户锁死在原地；
但每一次放行都要能解释清楚，不能假装数据是齐的。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable

from . import ai_exitmap
from .paths import PURITY, ensure_dirs

log = logging.getLogger("purity")

VERSION = 1
CACHE = PURITY
CACHE_TTL = 24 * 3600          # 单条结果保留 24 小时（IP 归属变化很慢）
KEEP_TTL = CACHE_TTL * 3       # 落盘时顺手剔掉 3 个 TTL 之外的旧条目
MAX_IPS = 400                  # 一次最多测这么多个 IP，防止几千节点的订阅打爆数据源

# 数据源写死成常量，不读环境变量：请求里带着节点出口 IP，任何能改环境的东西
# 都不该有本事把全机的查询改道到别的地址上去。
ONEIP_HOST = "https://ip.net.coffee"
ONEIP_TIMEOUT = 8.0
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# ──────────────── 评分权重（想改行为只动这一块） ────────────────
# 每个布尔标记命中一次的扣分。元组顺序 = 标签在面板上的出现顺序。
TAG_PENALTY: tuple[tuple[str, str, int], ...] = (
    ("is_tor", "Tor出口", 45),
    ("is_abuser", "被滥用", 40),
    ("is_proxy", "代理标记", 28),
    ("is_vpn", "VPN标记", 22),
    ("is_crawler", "爬虫库", 15),
    ("is_bogon", "保留地址", 30),
)
HOSTING_PENALTY = 30   # 机房 / 数据中心出口
MISMATCH_PENALTY = 18  # 落地国家 ≠ 画像里标称的国家
MAX_TAGS = 5
# 分档阈值与 One-IP 官方分档（>=75 good / 45-74 moderate）同源。
GRADE_ROWS: tuple[tuple[int, str, str], ...] = (
    (85, "极洁净", "ok"),
    (75, "良好", "good"),
    (45, "一般", "mid"),
)


def _f(v: Any, limit: float | None = 1000.0) -> float | None:
    """宽松转 float，拿不到就是 None。

    limit 用来挡明显越界的评分/百分比；时间戳要显式传 None —— 秒级时间戳有十位，
    过了 1000 就被当成脏数据丢掉，缓存会永远看起来是空的。
    """
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or (limit is not None and abs(f) > limit):   # NaN / 明显越界
        return None
    return round(f, 4)


def grade_of(s: int) -> tuple[str, str]:
    for floor, name, color in GRADE_ROWS:
        if s >= floor:
            return name, color
    return "较差", "bad"


def from_oneip(ip: str, d: dict[str, Any]) -> dict[str, Any]:
    """把 net.coffee 的字段摊成 score() 认识的结构（形状照抄 ipapi.is）。"""
    ctype = str(d.get("company_type") or "").lower()
    hosting = bool(d.get("is_datacenter")) or ctype == "hosting"
    trust = _f(d.get("trust_score"))
    if trust is not None and not 0 <= float(trust) <= 100:
        trust = None
    return {
        "ip": ip,
        "is_proxy": d.get("is_proxy"),
        "is_vpn": d.get("is_vpn"),
        "is_tor": d.get("is_tor"),
        "is_crawler": d.get("is_crawler"),
        "is_abuser": d.get("is_abuser"),
        "is_datacenter": d.get("is_datacenter"),
        "is_mobile": d.get("is_mobile"),
        "is_bogon": d.get("is_bogon"),
        "is_residential": d.get("isResidential"),
        # One-IP 自己的 0-100 信誉分，比本地扣分制权威，score() 会优先用它
        "trust_score": trust,
        "reddit_blocked": d.get("reddit_blocked"),
        "ai_verdict": d.get("ai_verdict") if isinstance(d.get("ai_verdict"), dict) else None,
        "datacenter": {"name": d.get("datacenter_name") or ""} if d.get("datacenter_name") else None,
        "location": {
            "country": d.get("country"),
            "country_code": d.get("countryCode") or d.get("country"),
            "city": d.get("city") or d.get("region") or "",
        },
        "asn": {"org": d.get("asOrganization") or d.get("asname") or "",
                "asn": d.get("asn"),
                "type": "hosting" if hosting else "isp"},
        "company": {"name": d.get("company_name") or d.get("asOrganization") or "",
                    "type": "hosting" if hosting else (ctype or "isp")},
        "_src": "one-ip",
    }


def score(info: dict[str, Any], expect_cc: str = "") -> dict[str, Any]:
    """0–100 的纯净度分，越高越干净；任何字段缺失都不会抛错。

    两条算路：
      · 有 trust_score → 直接用（多源聚合的结论，比本地按标记扣分权威）；
      · 没有 → 从 100 往下按标记扣（数据源退化时走这条）。
    本地只补一条数据源看不到的：出口实际落地国家与该 IP 所属国家是否一致。
    """
    if not isinstance(info, dict):
        info = {}
    loc = info.get("location") if isinstance(info.get("location"), dict) else {}
    asn = info.get("asn") if isinstance(info.get("asn"), dict) else {}
    comp = info.get("company") if isinstance(info.get("company"), dict) else {}
    cc = str(loc.get("country_code") or loc.get("country") or "").upper()
    expect = str(expect_cc or "").upper()

    is_hosting = bool(
        info.get("is_datacenter")
        or str(comp.get("type", "")).lower() == "hosting"
        or str(asn.get("type", "")).lower() == "hosting"
    )
    dc_obj = info.get("datacenter")
    dc = (dc_obj.get("datacenter") or dc_obj.get("name") or "") if isinstance(dc_obj, dict) else str(dc_obj or "")

    tags: list[str] = []
    trust = _f(info.get("trust_score"))
    if trust is not None and not 0 <= trust <= 100:
        trust = None    # 越界的分数当没有，宁可走本地扣分也不要一个假分数
    if trust is not None:
        s = int(round(trust))
        for key, tag, _p in TAG_PENALTY:
            if info.get(key):
                tags.append(tag)
        if is_hosting:
            tags.append("机房" + (("/" + dc) if dc else ""))
        elif info.get("is_residential") or info.get("is_mobile") or str(comp.get("type", "")).lower() == "isp":
            tags.append("住宅/ISP")
        elif comp.get("type"):
            tags.append(str(comp["type"]))
    else:
        s = 100
        for key, tag, penalty in TAG_PENALTY:
            if info.get(key):
                s -= penalty
                tags.append(tag)
        if is_hosting:
            s -= HOSTING_PENALTY
            tags.append("机房" + (("/" + dc) if dc else ""))
        elif info.get("is_mobile") or str(comp.get("type", "")).lower() == "isp":
            tags.append("住宅/ISP")
        elif comp.get("type"):
            tags.append(str(comp["type"]))

    mismatch = bool(expect and cc and expect != cc)
    if mismatch:
        s -= MISMATCH_PENALTY
        tags.append("落地≠标称(" + cc + ")")
    if info.get("reddit_blocked"):
        tags.append("Reddit拦截")
    av = info.get("ai_verdict")
    if isinstance(av, dict) and av.get("label"):
        label = str(av["label"]).strip()
        if label and label.lower() not in ("unknown", "n/a"):
            tags.append("AI:" + label[:10])

    s = max(0, min(100, int(s)))
    name, color = grade_of(s)
    return {
        "score": s,
        "grade": name,
        "color": color,
        "tags": tags[:MAX_TAGS],
        "ip": str(info.get("ip") or ""),
        "cc": cc,
        "is_hosting": is_hosting,
        "mismatch": mismatch,
        "trust": trust,
        # 详细地址用：数据源回包里带的国家名/城市/归属组织。少任何一项都不影响评分，
        # 只是界面上那一行少一段字，所以统一转成空串而不是缺键。
        "country": str(loc.get("country") or ""),
        "city": str(loc.get("city") or ""),
        "org": str(asn.get("org") or comp.get("name") or ""),
        "asn": asn.get("asn"),
        "src": str(info.get("_src") or ""),
        "via": str(info.get("via") or ""),
        "ts": time.time(),
    }


# ──────────────── 查询 ────────────────
def _http_get(url: str, timeout: float) -> dict[str, Any] | None:
    """默认取数：直连一次。trust_env=False —— 系统代理会把「走哪条路」改掉。"""
    import requests

    try:
        with requests.Session() as s:
            s.trust_env = False
            s.proxies = {}
            s.headers.update({"User-Agent": _UA})
            with s.get(url, timeout=min(15.0, timeout)) as r:
                if r.status_code != 200:
                    log.debug("one-ip HTTP %s", r.status_code)
                    return None
                d = r.json()
                return d if isinstance(d, dict) else None
    except Exception as e:  # noqa: BLE001
        log.debug("one-ip 查询失败: %s", e)
        return None


def lookup(ip: str, timeout: float = ONEIP_TIMEOUT,
           get: Callable[[str, float], dict | None] | None = None) -> dict[str, Any] | None:
    """查一个 IP 的纯净度记录；失败返回 None（由调用方当「未知」处理）。

    get 可注入，测试不需要网络。回包里 ip 对不上就丢弃 —— 数据源偶尔会
    回落到它自己的出口 IP，那种分数套到节点上等于随机评分。
    """
    ip = str(ip or "").strip()
    if not ip:
        return None
    fetch = get or _http_get
    for attempt in range(2):
        d = fetch(ONEIP_HOST + "/api/ip/lookup/" + ip, timeout)
        if isinstance(d, dict):
            if str(d.get("ip") or "") != ip:
                log.debug("one-ip 回包 IP 不符（要 %s，回 %s），丢弃", ip, d.get("ip"))
                return None
            info = from_oneip(ip, d)
            info["via"] = "direct"
            rec = score(info)
            rec["ip"] = ip
            return rec
        if attempt == 0:
            time.sleep(0.6)
    return None


# ──────────────── 缓存 ────────────────
_lock = threading.Lock()


def _load_raw() -> dict[str, Any]:
    if not CACHE.exists():
        return {}
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return d
        raise ValueError("缓存根节点不是对象")
    except Exception as e:  # noqa: BLE001
        # 读坏了不能当空：下一次 remember 会把几十个 IP 的结果覆盖成一条。
        log.warning("纯净度缓存损坏（%s），已另存 %s.bad", e, CACHE.name)
        try:
            CACHE.with_name(CACHE.name + ".bad").write_bytes(CACHE.read_bytes())
        except OSError:
            pass
        return {}


def _save(d: dict[str, Any]) -> None:
    """原子写：崩在中间会让整份缓存变成半截 JSON。"""
    ensure_dirs()
    try:
        tmp = CACHE.with_name(CACHE.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CACHE)
    except OSError as e:
        log.warning("写入纯净度缓存失败: %s", e)
        try:
            CACHE.with_name(CACHE.name + ".tmp").unlink(missing_ok=True)
        except OSError:
            pass


def load() -> dict[str, Any]:
    """返回未过期的记录（键是 IP）。单条脏数据只丢这一条。"""
    now = time.time()
    out: dict[str, Any] = {}
    for k, v in _load_raw().items():
        if not isinstance(v, dict):
            continue
        ts = _f(v.get("ts"), None)
        if ts is None:
            continue
        if now - ts < CACHE_TTL:
            out[str(k)] = v
    return out


def remember(rec: dict[str, Any]) -> None:
    """记一条结果并立即落盘。测一轮 IP 只有几十条，没必要搞延迟写。"""
    ip = str((rec or {}).get("ip") or "")
    if not ip:
        return
    with _lock:
        d = _load_raw()
        now = time.time()
        for k in [k for k, v in d.items()
                  if not isinstance(v, dict)
                  or (now - (_f(v.get("ts"), None) or 0)) >= KEEP_TTL]:
            d.pop(k, None)
        d[ip] = rec
        _save(d)


def get(ip: str) -> dict[str, Any] | None:
    """缓存里这个 IP 的（未过期的）记录；没有就是 None。"""
    return load().get(str(ip or ""))


def clear() -> None:
    if CACHE.exists():
        try:
            CACHE.unlink()
        except OSError as e:
            log.warning("删除纯净度缓存失败: %s", e)


# ──────────────── 门槛 ────────────────
def verdict(ip: str, floor: int, rec: dict[str, Any] | None = None) -> dict[str, Any]:
    """这个出口能不能进 AI 池。

    known=False 时不拦（放行但说清原因）；floor<=0 表示门槛关闭。
    """
    rec = rec if rec is not None else get(ip)
    known = bool(rec) and isinstance((rec or {}).get("score"), (int, float))
    out = {"ip": str(ip or ""), "floor": int(floor or 0), "known": known,
           "score": int(rec["score"]) if known else None,
           "grade": str((rec or {}).get("grade") or "") if known else "",
           "ok": True, "why": ""}
    if not known:
        out["why"] = "还没有纯净度数据（放行）"
        return out
    if out["floor"] <= 0:
        out["why"] = "门槛已关闭"
        return out
    if out["score"] >= out["floor"]:
        out["why"] = "纯净度 %d（%s）≥ 门槛 %d" % (out["score"], out["grade"], out["floor"])
        return out
    out["ok"] = False
    out["why"] = "纯净度 %d（%s）< 门槛 %d" % (out["score"], out["grade"], out["floor"])
    return out


def filter_pool(nodes: list, exitmap: dict[str, Any] | None, floor: int,
                recs: dict[str, Any] | None = None) -> dict[str, Any]:
    """按门槛滤一个出口池，返回保留下来的节点与被挡掉的名单。

    守一条硬规矩：**滤空不算数**。全被挡掉时保留原池并标 emptied=True ——
    空池会让配置生成跳过这个档案的组和 listener，账号的域名直接掉到主组，
    看起来像「程序坏了」；宁可让它用一个脏出口，也不能让它悄悄断开。
    """
    names = [str(n) for n in (nodes or [])]
    recs = recs if recs is not None else load()
    kept: list[str] = []
    dropped: list[list[Any]] = []
    unknown = 0
    for n in names:
        ip = ai_exitmap.ip_of(exitmap, n)
        if not ip:
            unknown += 1
            kept.append(n)
            continue
        v = verdict(ip, floor, recs.get(ip))
        if not v["known"]:
            unknown += 1
            kept.append(n)
            continue
        if v["ok"]:
            kept.append(n)
        else:
            dropped.append([n, ip, v["score"]])
    emptied = bool(names) and not kept
    out = {"pool": names if emptied else kept, "dropped": dropped,
           "unknown": unknown, "floor": int(floor or 0), "emptied": emptied}
    if emptied:
        log.warning("纯净度门槛（%s）把出口池清空了，本次不生效：保留全部 %d 个节点",
                    floor, len(names))
    return out


# ──────────────── 批量测量 ────────────────
def measure(ips: list, force: bool = False, timeout: float = ONEIP_TIMEOUT,
            get: Callable[[str, float], dict | None] | None = None,
            on_progress: Callable[[int, int, str], None] | None = None) -> dict[str, Any]:
    """挨个查这些出口 IP，返回本轮的结果统计。已经新鲜的不重查（force 才重查）。"""
    want: list[str] = []
    seen: set = set()
    for ip in ips or []:
        ip = str(ip or "").strip()
        if not ip or ip in seen:
            continue
        seen.add(ip)
        want.append(ip)
    if len(want) > MAX_IPS:
        log.warning("出口太多（%d 个），这一轮只测前 %d 个", len(want), MAX_IPS)
        want = want[:MAX_IPS]

    cached = {} if force else load()
    todo = [ip for ip in want if ip not in cached]
    out: dict[str, Any] = {"ips": len(want), "scored": 0, "reused": len(want) - len(todo),
                           "failed": {}, "records": {}}
    started = time.time()
    for i, ip in enumerate(todo):
        if on_progress:
            try:
                on_progress(i, len(todo), ip)
            except Exception:  # noqa: BLE001
                pass
        rec = lookup(ip, timeout=timeout, get=get)
        if rec is None:
            out["failed"][ip] = "查询失败"
            continue
        remember(rec)
        out["records"][ip] = rec
        out["scored"] += 1
    if not force:
        for ip in want:
            if ip in cached:
                out["records"][ip] = cached[ip]
    out["ms"] = int((time.time() - started) * 1000)
    log.info("纯净度：%d 个出口，新测 %d，复用 %d，失败 %d（%.1f 秒）",
             out["ips"], out["scored"], out["reused"], len(out["failed"]), out["ms"] / 1000.0)
    return out


def summary(floor: int = 60, recs: dict[str, Any] | None = None) -> dict[str, Any]:
    """给状态页的一行统计。"""
    recs = recs if recs is not None else load()
    scores = [int(r["score"]) for r in recs.values() if isinstance(r.get("score"), (int, float))]
    below = [ip for ip in recs if isinstance(recs[ip].get("score"), (int, float))
             and int(recs[ip]["score"]) < int(floor or 0)]
    newest = max((float(r.get("ts") or 0) for r in recs.values()), default=0.0)
    return {
        "scored": len(scores),
        "avg": int(round(sum(scores) / len(scores))) if scores else None,
        "floor": int(floor or 0),
        "below": len(below),
        "unknown": None,   # 由调用方按出口表补：缓存里有分数≠出口表里都有
        "measured_at": int(newest) if newest else 0,
        "age_s": int(time.time() - newest) if newest else None,
    }


__all__ = ["CACHE", "CACHE_TTL", "ONEIP_HOST", "TAG_PENALTY", "GRADE_ROWS",
           "grade_of", "from_oneip", "score", "lookup", "load", "remember", "get",
           "clear", "verdict", "filter_pool", "measure", "summary", "VERSION"]
