"""生成 mihomo 配置。

Moor 的配置比 VPNTray 小一个数量级：一个主组、每个账号一个组、每个账号一个
本地端口。判断只有一条必须守住的：**配置里任何地方引用了不存在的策略名，
mihomo 会整份 fatal 起不来**，界面上的表现是「全部节点都挂了」。
所以组、listener、规则必须用同一个判断生成，最后再统一 sanitize 一遍兜底。
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable

import yaml

from . import aiaccounts, ai_exitmap, purity as purity_mod
from .paths import CONFIG
from .settings import port_setting as _port

log = logging.getLogger("configgen")

SPECIAL_POLICIES = {"DIRECT", "REJECT", "PASS", "GLOBAL", "COMPATIBLE"}
RULE_MODIFIERS = {"no-resolve", "src", "dst"}

# 每个服务走哪些域名。同一个服务只允许有一个启用档案，否则域名不知道指谁。
SERVICE_DOMAINS: dict[str, tuple[str, ...]] = {
    "anthropic": ("anthropic.com", "claude.ai", "claude.com"),
    "openai": ("openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com"),
    "google-gemini": ("gemini.google.com", "generativelanguage.googleapis.com", "aistudio.google.com"),
    "xai": ("x.ai", "grok.com"),
    "perplexity": ("perplexity.ai",),
    "cursor": ("cursor.com", "cursor.sh"),
    "custom": (),
}

GROUP_MAIN = "出口"


def _clean_name(name: str, used: set) -> str:
    """节点名要能安全出现在规则里：逗号是规则分隔符，换行会毁掉 YAML。"""
    clean = re.sub(r"[,\r\n]+", " ", str(name or "")).strip() or "节点"
    if clean not in used:
        used.add(clean)
        return clean
    i = 2
    while clean + " #" + str(i) in used:
        i += 1
    clean = clean + " #" + str(i)
    used.add(clean)
    return clean


def _policy_names(cfg: dict) -> set:
    names = {str(p.get("name")) for p in cfg.get("proxies") or [] if isinstance(p, dict)}
    names |= {str(g.get("name")) for g in cfg.get("proxy-groups") or [] if isinstance(g, dict)}
    return names | SPECIAL_POLICIES


def _rule_policy(rule: str) -> str:
    parts = [x.strip() for x in str(rule).split(",")]
    head = parts[0].upper()
    if head in ("MATCH", "FINAL"):
        return parts[1] if len(parts) > 1 else ""
    if head.startswith(("AND", "OR", "NOT")) or head in ("SUB-RULE",):
        return parts[-1] if len(parts) > 1 else ""
    if head == "RULE-SET":
        return parts[2] if len(parts) > 2 else ""
    for token in reversed(parts[1:]):
        if token and token.lower() not in RULE_MODIFIERS:
            return token
    return ""


def _rewire(rule: str, policy: str, target: str) -> str:
    """只替换最后的策略位，域名段一个字都不动。"""
    pos = rule.rfind(policy)
    if pos < 0:
        return rule
    return rule[:pos] + target + rule[pos + len(policy):]


def _sanitize(cfg: dict, main_group: str = "") -> dict:
    """把悬空的策略引用改到主组。内核遇到悬空规则会整份 fatal。"""
    known = _policy_names(cfg)
    main = main_group if main_group in known else GROUP_MAIN
    if main not in known:
        mains = [g.get("name") for g in cfg.get("proxy-groups") or [] if isinstance(g, dict)]
        main = str(mains[0]) if mains else "DIRECT"

    fixed_rules = 0
    rules = []
    for rule in cfg.get("rules") or []:
        text = str(rule)
        policy = _rule_policy(text)
        if policy and policy not in known:
            text = _rewire(text, policy, main)
            fixed_rules += 1
            log.warning("规则指向不存在的策略 %r，改指 %s：%s", policy, main, rule)
        rules.append(text)
    cfg["rules"] = rules

    fixed_ln = 0
    for item in cfg.get("listeners") or []:
        if not isinstance(item, dict):
            continue
        proxy = str(item.get("proxy") or "")
        if proxy and proxy not in known:
            item["proxy"] = main
            fixed_ln += 1
            log.warning("listener %s 指向不存在的策略 %r，改指 %s", item.get("name"), proxy, main)
    if fixed_rules or fixed_ln:
        log.info("配置自检：修好 %d 条规则、%d 个 listener", fixed_rules, fixed_ln)
    return cfg


def _gate(pool: list, exitmap: dict | None, prof: dict, floor: int,
          purity_map: dict | None) -> tuple[list, dict]:
    """过一遍纯净度门槛。滤空不算数（见 purity.filter_pool 的说明）。"""
    own = prof.get("purity_floor")
    try:
        use = int(own) if isinstance(own, (int, float)) else int(floor)
    except (TypeError, ValueError):
        use = int(floor)
    gate = purity_mod.filter_pool(pool, exitmap, use, recs=purity_map)
    info = {"floor": gate["floor"], "dropped": gate["dropped"],
            "unknown": gate["unknown"], "emptied": gate["emptied"]}
    if gate["dropped"]:
        log.info("档案 %s 的出口池按纯净度门槛挡掉 %d 个节点（门槛 %s）",
                 prof.get("id"), len(gate["dropped"]), gate["floor"])
    return list(gate["pool"]), info


def _profile_groups(node_names: list, profiles: list, exitmap: dict | None,
                    purity_map: dict | None = None, floor: int = 60) -> tuple[list, list]:
    """每个启用档案一个 select 组，成员限定在它锁定的出口池里。

    池子为空宁可不建组 —— 建了空组等于让它选中一个不存在的节点。
    纯净度门槛在池子确定之后、写进组之前生效；把池子滤空时门槛自动让路。
    """
    groups: list[dict] = []
    made: list[dict] = []
    for prof in profiles or []:
        if not prof.get("enabled", True):
            continue
        name = str(prof.get("bind_group") or aiaccounts.bind_group(str(prof.get("id"))))
        locked = str(prof.get("locked_ip") or "")
        if locked and exitmap:
            pool = [n for n in ai_exitmap.pool(exitmap, locked) if n in node_names]
        elif locked:
            pool = []
        else:
            pool = list(node_names)
        if not pool:
            log.warning("档案 %s 的出口池是空的，不建组（锁 %s）", name, locked or "未锁")
            continue
        pool, gate = _gate(pool, exitmap, prof, floor, purity_map)
        pin = str(prof.get("bind_node") or "")
        if pin in pool:
            pool.remove(pin)
            pool.insert(0, pin)
        groups.append({"name": name, "type": "select", "proxies": pool})
        subs = _service_groups(groups, name, prof, node_names, locked, exitmap,
                               purity_map, floor)
        made.append({"name": name, "profile": prof, "pool": pool, "gate": gate,
                     "services": subs})
    return groups, made


def _service_groups(groups: list, base_name: str, prof: dict, node_names: list,
                    locked: str, exitmap: dict | None, purity_map: dict | None,
                    floor: int) -> list:
    """一个账号里的「按服务分锁」：每个分锁服务再建一个 select 组。

    这一步只造组，不碰 listener —— 端口是 _assign_ports 统一发的，因为规则里的
    IN-PORT 必须和 listener 端口逐位相同，分两处算迟早对不上。
    """
    locks = aiaccounts.service_locks(prof)
    if not locks:
        return []
    made: list[dict] = []
    # 按 SERVICE_DOMAINS 的固定顺序走，配置每次生成都字节级可比
    for svc in SERVICE_DOMAINS:
        ip = str(locks.get(svc) or "")
        if not ip or ip == locked:
            continue
        pool = [n for n in ai_exitmap.pool(exitmap, ip) if n in node_names] if exitmap else []
        if not pool:
            log.warning("档案 %s 的 %s 分锁 %s 没有可用节点，这一路继续走主组",
                        base_name, svc, ip)
            continue
        pool, gate = _gate(pool, exitmap, prof, floor, purity_map)
        gname = base_name + "-" + svc
        groups.append({"name": gname, "type": "select", "proxies": pool})
        made.append({"service": svc, "group": gname, "ip": ip,
                     "pool": pool, "gate": gate})
    return made


def reserved_ports(settings: Any) -> set:
    """档案端口不能占的：混合端口、控制端口、界面端口。"""
    return {_port(settings, "mixed_port", 7891), _port(settings, "controller_port", 9091),
            _port(settings, "ui_port", 7911)}


def profile_ports(profiles: list, settings: Any) -> dict:
    """{档案 id: 本地端口}。配置生成和状态页都只认这一份（见 aiaccounts.port_plan）。"""
    return aiaccounts.port_plan(profiles, _port(settings, "port_base", 17891),
                                reserved_ports(settings))


def _assign_ports(made: list, settings: Any, profiles: list | None = None) -> None:
    """端口只在这里发一次：listener 和规则里的 IN-PORT 必须是同一个数。

    按「全部档案」算，不按「建出了组的档案」算：停用或池子为空的档案也占着端口，
    否则它后面的档案会整体错一格，用户工具里填的端口就指到了别的账号上。
    """
    plan = profile_ports(profiles if profiles is not None
                         else [item["profile"] for item in made], settings)
    for item in made:
        port = plan.get(str(item["profile"].get("id") or ""), 0)
        if not port:
            log.warning("档案 %s 拿不到本地端口（端口基数太大？）", item["profile"].get("id"))
        item["port"] = port


def _profile_listeners(made: list) -> list:
    out = []
    for item in made:
        pid = str(item["profile"].get("id") or "")
        port = int(item.get("port") or 0)
        if not port:
            continue
        listener = {
            "name": "ai-" + pid,
            "type": "mixed",
            "port": port,
            "listen": "127.0.0.1",
        }
        # 有分锁的档案不能写 listener 级 proxy：它会把整个端口钉在一个组上，
        # 域名规则根本没机会生效。其余情况保持老样子（规则少一层，行为更直观）。
        if not item.get("services"):
            listener["proxy"] = item["name"]
        out.append(listener)
    return out


def _profile_rules(made: list) -> list:
    """端口内的分流规则 + 全局域名规则。

    顺序很重要：IN-PORT 那几条必须排在最前面，否则同域名的全局规则会先命中，
    分锁就等于没设。全局域名规则也跳过已被分锁覆盖的服务。
    """
    ported: list[str] = []
    fallback: list[str] = []
    scoped: dict[str, str] = {}      # 服务 → 在它上面分锁的档案 id
    for item in made:
        port = int(item.get("port") or 0)
        subs = item.get("services") or []
        if not port or not subs:
            continue
        for sub in subs:
            svc = str(sub["service"])
            scoped.setdefault(svc, str(item["profile"].get("id") or ""))
            for domain in SERVICE_DOMAINS.get(svc, ()):
                ported.append("AND,((IN-PORT,%d),(DOMAIN-SUFFIX,%s)),%s"
                              % (port, domain, sub["group"]))
        fallback.append("IN-PORT,%d,%s" % (port, item["name"]))

    by_service: dict[str, list] = {}
    for item in made:
        service = str(item["profile"].get("service") or "custom")
        by_service.setdefault(service, []).append(item)
    rules = []
    for service, items in by_service.items():
        if service in scoped:
            # 同一个域名只能指一个组。被分锁的服务不再插全局规则 —— 但要说出来：
            # 这是跨档案的影响（A 分了锁，B 的全局规则也跟着消失），沉默会让人
            # 以为是自己写错了。走 listener proxy 的流量不受影响。
            owner = scoped[service]
            owners = [str(i["profile"].get("id") or "") for i in items]
            if owner and owner not in owners:
                log.info("服务 %s 被档案 %s 分了锁，%s 的全局域名规则这一轮不插",
                         service, owner, "/".join(owners))
            continue
        if len(items) > 1:
            log.warning("服务 %s 有 %d 个档案，域名不插规则（同一个域名只能指一个组）", service, len(items))
            continue
        group = items[0]["name"]
        for domain in SERVICE_DOMAINS.get(service, ()):
            rules.append("DOMAIN-SUFFIX," + domain + "," + group)
    return ported + fallback + rules


def build(sub: dict, settings: Any, profiles: list | None = None,
          exitmap: dict | None = None, purity_map: dict | None = None) -> dict:
    """把订阅节点 + 账号档案拼成一份完整配置。"""
    used: set = set()
    proxies = []
    for raw in (sub or {}).get("proxies") or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        item["name"] = _clean_name(str(raw.get("name") or ""), used)
        proxies.append(item)
    node_names = [str(p["name"]) for p in proxies]

    if profiles is None or exitmap is None:
        db = aiaccounts.load()
        profiles = profiles if profiles is not None else list(db.get("profiles") or [])
        exitmap = exitmap if exitmap is not None else ai_exitmap.load()
    if purity_map is None:
        purity_map = purity_mod.load()
    try:
        floor = int(settings.get("purity_floor") or 60)
    except (TypeError, ValueError):
        floor = 60

    groups: list[dict] = [{
        "name": GROUP_MAIN,
        "type": "select",
        "proxies": node_names + (["DIRECT"] if node_names else []),
    }]
    prof_groups, made = _profile_groups(node_names, profiles, exitmap, purity_map, floor)
    groups.extend(prof_groups)
    _assign_ports(made, settings, profiles)

    rules = _profile_rules(made) + ["MATCH," + GROUP_MAIN]

    cfg = {
        "mixed-port": _port(settings, "mixed_port", 7891),
        "allow-lan": False,
        "bind-address": "127.0.0.1",
        "mode": "rule",
        "log-level": "warning",
        "ipv6": False,
        "unified-delay": True,
        "tcp-concurrent": True,
        "external-controller": "127.0.0.1:" + str(_port(settings, "controller_port", 9091)),
        "secret": str(settings.get("secret") or ""),
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "default-nameserver": ["223.5.5.5", "119.29.29.29"],
            "nameserver": ["223.5.5.5", "119.29.29.29"],
            "proxy-server-nameserver": ["https://dns.alidns.com/dns-query", "https://doh.pub/dns-query"],
        },
        "proxies": proxies,
        "proxy-groups": groups,
        "listeners": _profile_listeners(made),
        "rules": rules,
    }
    return _sanitize(cfg, str(settings.get("main_group") or GROUP_MAIN))


def write(cfg: dict, path: Path | None = None) -> Path:
    """原子写盘：先写 .tmp 再 replace，内核 reload 时不会读到半个文件。"""
    target = Path(path or CONFIG)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=4096)
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".yaml", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    log.info("配置已写入 %s（%d 个节点，%d 条规则）", target, len(cfg.get("proxies") or []), len(cfg.get("rules") or []))
    return target


def read(path: Path | None = None) -> dict:
    try:
        with open(path or CONFIG, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


__all__ = ["build", "write", "read", "SERVICE_DOMAINS", "GROUP_MAIN", "_sanitize", "_rule_policy",
           "_rewire", "profile_ports", "reserved_ports"]
