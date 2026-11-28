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

from . import aiaccounts, ai_exitmap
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


def _profile_groups(node_names: list, profiles: list, exitmap: dict | None) -> tuple[list, list]:
    """每个启用档案一个 select 组，成员限定在它锁定的出口池里。

    池子为空宁可不建组 —— 建了空组等于让它选中一个不存在的节点。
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
        pin = str(prof.get("bind_node") or "")
        if pin in pool:
            pool.remove(pin)
            pool.insert(0, pin)
        groups.append({"name": name, "type": "select", "proxies": pool})
        made.append({"name": name, "profile": prof, "pool": pool})
    return groups, made


def _profile_listeners(made: list, settings: Any) -> list:
    base = _port(settings, "port_base", 17891)
    out = []
    for index, item in enumerate(made):
        pid = str(item["profile"].get("id") or "")
        port = base + index
        if port > 65535:
            log.warning("端口基数太大，档案 %s 拿不到端口", pid)
            continue
        out.append({
            "name": "ai-" + pid,
            "type": "mixed",
            "port": port,
            "listen": "127.0.0.1",
            "proxy": item["name"],
        })
    return out


def _profile_rules(made: list) -> list:
    by_service: dict[str, list] = {}
    for item in made:
        service = str(item["profile"].get("service") or "custom")
        by_service.setdefault(service, []).append(item)
    rules = []
    for service, items in by_service.items():
        if len(items) > 1:
            log.warning("服务 %s 有 %d 个档案，域名不插规则（同一个域名只能指一个组）", service, len(items))
            continue
        group = items[0]["name"]
        for domain in SERVICE_DOMAINS.get(service, ()):
            rules.append("DOMAIN-SUFFIX," + domain + "," + group)
    return rules


def build(sub: dict, settings: Any, profiles: list | None = None,
          exitmap: dict | None = None) -> dict:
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

    groups: list[dict] = [{
        "name": GROUP_MAIN,
        "type": "select",
        "proxies": node_names + (["DIRECT"] if node_names else []),
    }]
    prof_groups, made = _profile_groups(node_names, profiles, exitmap)
    groups.extend(prof_groups)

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
        "listeners": _profile_listeners(made, settings),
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


__all__ = ["build", "write", "read", "SERVICE_DOMAINS", "GROUP_MAIN", "_sanitize", "_rule_policy", "_rewire"]
