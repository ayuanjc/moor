"""订阅：下载、解析、挑出真节点。

市面上的机场有三种给法，Moor 都得认：
1. mihomo/clash 的 YAML（proxies + proxy-groups）
2. 分享链接文本（ss:// vmess:// trojan:// ...，v2rayN / Shadowrocket 的那套）
3. 干脆返回一个网页（订阅到期、链接失效、或者这个链接只认某个客户端的 UA）

第 3 种最容易骗过程序：HTTP 200、有内容、能解析，但节点全是
「使用的设备过多」「不支持您的代理软件」这类占位。占位节点必须当失败处理，
否则会把好配置覆盖成一堆假节点，用户看到的是「全部节点都挂了」。
"""
from __future__ import annotations

import base64
import logging
import re
from urllib.parse import urlsplit

import requests
import yaml

from . import sublinks
from .paths import SUB_CACHE

log = logging.getLogger("subscription")


class SubscriptionError(Exception):
    """订阅内容不可用（区别于网络错误）。"""


INFO_MARKERS = (
    "剩余流量", "到期", "过期", "距离下次", "套餐", "重置", "官网", "客服",
    "订阅", "流量", "群组", "设备", "倍率", "公告", "禁止", "警告", "提示",
    "使用的设备过多", "设备过多", "设备超限", "同时在线", "登录设备", "设备数",
    "不支持您的代理软件", "换用支持", "请换用", "官网地址", "获取新订阅",
)

UA_CANDIDATES = ("clash.meta", "v2rayN/6.31", "ClashforWindows/0.20.39")

# 只有「格式问题」值得换个 UA 再试一口。账号级软拒绝不是格式问题，
# 换 UA 只会拿到另一种假内容（实测同一链接三种 UA 给三份不同的占位）。
_UA_RETRY_HINTS = (
    "不是 YAML", "是网页不是订阅", "分享链接格式", "proxy-groups",
    "不是字典", "解析失败",
)


def is_info_node(name: str) -> bool:
    text = str(name or "")
    return any(marker in text for marker in INFO_MARKERS)


def _ua_order(preferred: str) -> list:
    order = [preferred] if preferred else []
    for ua in UA_CANDIDATES:
        if ua not in order:
            order.append(ua)
    return order


def _maybe_base64(text: str) -> str:
    """有些机场给的是整串 base64 的节点列表。

    base64 至少有四种变体：标准 / URL-safe、带 / 不带 padding。只认「长度能被 4
    整除的标准串」不够，剩下的会被原样丢给 YAML，用户只看到「不是 YAML 字典」。
    """
    s = text.strip()
    if "proxies:" in s or "://" in s:
        return s
    compact = "".join(s.split()).replace("-", "+").replace("_", "/").rstrip("=")
    if len(compact) < 32:
        return s
    try:
        raw = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=False)
    except Exception:  # noqa: BLE001
        return s
    try:
        dec = raw.decode("utf-8")
    except UnicodeDecodeError:
        dec = raw.decode("gb18030", "ignore")
    return dec if ("proxies:" in dec or "://" in dec) else s


def parse(text: str) -> dict:
    """文本 → {"proxies": [...]}。不联网、不落盘。"""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    if not isinstance(text, str) or not text.strip():
        raise SubscriptionError("订阅是空的（0 字节）—— 链接可能已失效，或机场在限流")
    head = text.lstrip()[:400].lower()
    if head.startswith("<") or "<html" in head or "<!doctype html" in head:
        raise SubscriptionError(
            "机场返回的是网页不是订阅 —— 多半是订阅到期、链接失效，"
            "或者这个链接只认某个客户端的 UA"
        )

    text = _maybe_base64(text)

    if sublinks.is_link_sub(text):
        cfg = sublinks.parse_sub(text)
        proxies = [p for p in cfg.get("proxies") or [] if not is_info_node(p.get("name"))]
        if not proxies:
            raise SubscriptionError(
                "订阅是分享链接格式，但里面全是占位节点 —— 多半是设备数超限或套餐到期"
            )
        cfg["proxies"] = proxies
        return cfg

    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise SubscriptionError("订阅内容不是 YAML：" + str(e)[:200]) from e
    if not isinstance(cfg, dict):
        raise SubscriptionError("订阅内容不是 YAML 字典（开头是：" + text.lstrip()[:40] + "）")
    if not cfg.get("proxies") and not cfg.get("proxy-providers"):
        raise SubscriptionError("订阅里没有 proxies 段")

    cfg.setdefault("proxy-groups", [])
    inline = cfg.get("proxies") or []
    if inline and all(is_info_node(p.get("name")) for p in inline if isinstance(p, dict)):
        raise SubscriptionError(
            "订阅里没有可用节点，机场返回：" + str(inline[0].get("name"))
            + " —— 多半是设备数超限/账号被限流，先关掉其它客户端再更新"
        )
    return cfg


# 国旗表情是两段区域指示符拼出来的，另有英格兰/苏格兰那套 tag 序列，
# 再叠上变体选择符与零宽连接符。机场习惯把它们挂在每个节点名前面。
_FLAG_RE = re.compile(
    "[\U0001F1E6-\U0001F1FF"
    "\U0001F3F4\U000E0020-\U000E007F"
    "\uFE0F\u200D]"
)


def strip_decoration(name) -> str:
    """去掉节点名里的国旗与不可见连接符，压掉多余空白。

    国旗不携带信息（地区另有字段），却会在控制台、日志、配置文件里反复触发
    编码问题，界面里也不该出现。名字只用于显示与选择，改它不影响协议。
    """
    out = _FLAG_RE.sub("", str(name or ""))
    out = re.sub(r"\s{2,}", " ", out).strip()
    out = re.sub(r"^[\s|·-]+", "", out)
    return re.sub(r"[\s|·-]+$", "", out)


def normalize(cfg: dict) -> dict:
    """筛掉占位节点与字段不全的条目，返回可直接写配置的形态。"""
    raw = [p for p in cfg.get("proxies") or [] if isinstance(p, dict)]
    if not raw and cfg.get("proxy-providers"):
        raise SubscriptionError("这个订阅用的是 proxy-providers，Moor 暂不支持，换一条订阅")
    proxies = []
    seen: dict[str, int] = {}
    for item in raw:
        name = strip_decoration(item.get("name"))
        if not name or is_info_node(name):
            continue
        if not item.get("type") or not item.get("server") or not item.get("port"):
            continue
        n = seen.get(name, 0) + 1
        seen[name] = n
        if n > 1:
            # 剥掉装饰后可能撞名，内核遇到重名会拒绝整份配置
            name = name + " #" + str(n)
        proxies.append(dict(item, name=name))
    if not proxies:
        raise SubscriptionError("订阅里没有可用节点（机场可能限流、设备数超限或套餐到期）")
    return {"proxies": proxies}


def fetch(url: str, ua: str = "", timeout: int = 25) -> str:
    session = requests.Session()
    session.trust_env = False  # 不吃系统代理环境变量：订阅要直连才准
    headers = {"User-Agent": ua or "clash.meta", "Accept": "*/*"}
    resp = session.get(url, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        raise SubscriptionError("订阅地址返回 HTTP " + str(resp.status_code))
    return resp.text


def fetch_and_parse(url: str, ua: str = "clash.meta", timeout: int = 25) -> tuple:
    """下载 + 解析，格式问题就换 UA 再试；网络错误直接抛（换 UA 没用）。"""
    if not str(url or "").strip():
        raise SubscriptionError("还没填订阅地址")
    last = None
    for candidate in _ua_order(ua):
        text = fetch(url, candidate, timeout)
        if not text.strip():
            raise SubscriptionError("订阅是空的（0 字节）—— 链接可能已失效")
        try:
            return text, parse(text), candidate
        except SubscriptionError as e:
            last = e
            msg = str(e)
            if not any(hint in msg for hint in _UA_RETRY_HINTS):
                raise
            log.info("UA %s 拿到不可用的内容（%s），换一个再试", candidate, msg[:60])
    raise SubscriptionError("三种 UA 都拿不到可用订阅 —— " + str(last))


def clean_urls(urls) -> list:
    """去空、去首尾空白、去重（保序）。订阅地址里可能带 token，只做字符串比较。"""
    out: list = []
    for item in urls or ():
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def safe_host(url: str) -> str:
    """只回主机名，不带路径与 token —— 日志、通知里出现的是它。"""
    try:
        return urlsplit(str(url or "")).hostname or ""
    except ValueError:
        return ""


def _complain(cands: list, errors: list) -> str:
    parts = []
    for i, (url, msg) in enumerate(errors):
        who = "主订阅" if i == 0 else "备用 " + str(i)
        host = safe_host(url)
        parts.append(who + ("（" + host + "）" if host else "") + "：" + str(msg)[:60])
    head = "两条以上的订阅都不通" if len(cands) > 1 else "订阅不可用"
    return head + " —— " + "；".join(parts)


def try_sources(urls, ua: str = "clash.meta", timeout: int = 25, fetch_one=None) -> tuple:
    """按「主 → 备用」的顺序挨个拉，返回 (订阅, 命中的地址, 失败清单)。

    fetch_one 可注入（测试用零网络），默认走 import_url。
    全部失败才抛 SubscriptionError，消息里逐条写清原因 —— 用户要能区分
    「主订阅到期」和「备用链接也死了」，而不是只看到一句「订阅失败」。

    注意：只有成功的那一条会写 SUB_CACHE，失败不会毁掉手上还能用的配置。
    """
    cands = clean_urls(urls)
    if not cands:
        raise SubscriptionError("订阅地址是空的")
    fetch_one = fetch_one or (lambda u: import_url(u, ua, timeout))
    errors: list = []
    for idx, url in enumerate(cands):
        try:
            sub = fetch_one(url)
        except SubscriptionError as e:
            errors.append((url, str(e)))
        except Exception as e:  # noqa: BLE001
            errors.append((url, "下载失败：" + str(e)))
        else:
            if errors:
                log.info("订阅由第 %d 条提供（前面 %d 条不可用）：%s",
                         idx + 1, len(errors), safe_host(url) or "本机")
            return sub, url, errors
        log.warning("订阅不可用（%s）：%s", safe_host(url) or ("第 %d 条" % (idx + 1)),
                    errors[-1][1][:80])
    raise SubscriptionError(_complain(cands, errors))


def load_cache() -> dict:
    try:
        with open(SUB_CACHE, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(cfg: dict) -> None:
    text = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=4096)
    tmp = SUB_CACHE.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(SUB_CACHE)


def import_url(url: str, ua: str = "clash.meta", timeout: int = 25) -> dict:
    """高层入口：下载 → 解析 → 归一 → 落缓存。返回归一后的订阅。"""
    _raw, cfg, used_ua = fetch_and_parse(url, ua, timeout)
    sub = normalize(cfg)
    sub["_ua"] = used_ua
    sub["_url"] = url
    save_cache({"proxies": sub["proxies"], "url": url, "ua": used_ua})
    log.info("订阅可用：%d 个节点（UA %s）", len(sub["proxies"]), used_ua)
    return sub


__all__ = [
    "SubscriptionError", "is_info_node", "parse", "normalize", "strip_decoration",
    "fetch", "fetch_and_parse", "load_cache", "save_cache", "import_url",
    "clean_urls", "safe_host", "try_sources",
    "UA_CANDIDATES",
]
