"""纯净度：分怎么算、缓存怎么守、门槛怎么放行。

零网络：回包一律用注入的 get；缓存一律指向临时目录，不碰真实 data/。
"""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, configgen, purity


def exitmap_of(pairs: dict) -> dict:
    """pairs: {ip: [节点名...]} → 一份最小可用的画像。"""
    exits, node_map = {}, {}
    for ip, nodes in pairs.items():
        exits[ip] = {"loc": "SG", "colo": "SIN", "source": "claude.ai", "nodes": list(nodes)}
        for n in nodes:
            node_map[n] = ip
    return {"exits": exits, "node_map": node_map}


def rec(ip: str, score: int, **kw) -> dict:
    out = {"ip": ip, "score": score, "grade": purity.grade_of(score)[0],
           "ts": time.time()}
    out.update(kw)
    return out


class GradeTest(unittest.TestCase):
    def test_分档边界(self):
        self.assertEqual(purity.grade_of(100), ("极洁净", "ok"))
        self.assertEqual(purity.grade_of(85), ("极洁净", "ok"))
        self.assertEqual(purity.grade_of(84), ("良好", "good"))
        self.assertEqual(purity.grade_of(75), ("良好", "good"))
        self.assertEqual(purity.grade_of(74), ("一般", "mid"))
        self.assertEqual(purity.grade_of(45), ("一般", "mid"))
        self.assertEqual(purity.grade_of(44), ("较差", "bad"))
        self.assertEqual(purity.grade_of(0), ("较差", "bad"))


class ScoreTest(unittest.TestCase):
    def test_有trust就用trust(self):
        out = purity.score({"ip": "1.1.1.1", "trust_score": 92,
                            "company": {"type": "isp"}})
        self.assertEqual(out["score"], 92)
        self.assertEqual(out["grade"], "极洁净")
        self.assertEqual(out["trust"], 92)
        self.assertIn("住宅/ISP", out["tags"])

    def test_没有trust按标记扣分(self):
        out = purity.score({"ip": "1.1.1.1", "is_tor": True, "is_datacenter": True,
                            "datacenter": {"name": "DigitalOcean"}})
        # 100 - 45(Tor) - 30(机房)
        self.assertEqual(out["score"], 25)
        self.assertEqual(out["grade"], "较差")
        self.assertTrue(out["is_hosting"])
        self.assertIn("机房/DigitalOcean", out["tags"])

    def test_落地国家不符再扣一次(self):
        base = purity.score({"ip": "1.1.1.1", "trust_score": 80,
                             "location": {"country_code": "US"}})
        bad = purity.score({"ip": "1.1.1.1", "trust_score": 80,
                            "location": {"country_code": "US"}}, expect_cc="SG")
        self.assertEqual(base["score"], 80)
        self.assertEqual(bad["score"], 62)
        self.assertTrue(bad["mismatch"])
        self.assertTrue(any("落地≠标称" in t for t in bad["tags"]))

    def test_分数不越界_标签最多五个(self):
        out = purity.score({"ip": "1.1.1.1", "is_tor": True, "is_abuser": True,
                            "is_proxy": True, "is_vpn": True, "is_crawler": True,
                            "is_bogon": True, "is_datacenter": True,
                            "reddit_blocked": True, "ai_verdict": {"label": "bad"}})
        self.assertEqual(out["score"], 0)
        self.assertEqual(len(out["tags"]), purity.MAX_TAGS)

    def test_脏字段不抛错(self):
        for info in ({}, {"trust_score": "abc"}, {"location": "not-a-dict"},
                     {"company": 5}, {"trust_score": 999}, None):
            out = purity.score(info)
            self.assertIsInstance(out["score"], int)
            self.assertTrue(0 <= out["score"] <= 100)

    def test_越界trust当没有(self):
        out = purity.score({"ip": "1.1.1.1", "trust_score": 500})
        self.assertIsNone(out["trust"])
        self.assertEqual(out["score"], 100)


class FromOneipTest(unittest.TestCase):
    def test_字段摊平(self):
        info = purity.from_oneip("1.1.1.1", {
            "ip": "1.1.1.1", "trust_score": 77, "countryCode": "SG",
            "company_type": "hosting", "datacenter_name": "Hetzner",
            "asOrganization": "Hetzner Online", "isResidential": False,
        })
        self.assertEqual(info["trust_score"], 77)
        self.assertTrue(info["is_datacenter"] is None or info["is_datacenter"] is False)
        self.assertEqual(info["company"]["type"], "hosting")
        self.assertEqual(info["datacenter"], {"name": "Hetzner"})
        self.assertEqual(info["location"]["country_code"], "SG")
        self.assertEqual(info["_src"], "one-ip")

    def test_越界trust被丢掉(self):
        info = purity.from_oneip("1.1.1.1", {"ip": "1.1.1.1", "trust_score": 120})
        self.assertIsNone(info["trust_score"])
        self.assertEqual(purity.score(info)["score"], 100)


class LookupTest(unittest.TestCase):
    def test_成功(self):
        calls = []

        def get(url, timeout):
            calls.append(url)
            return {"ip": "9.9.9.9", "trust_score": 88, "countryCode": "JP"}

        out = purity.lookup("9.9.9.9", get=get)
        self.assertEqual(out["ip"], "9.9.9.9")
        self.assertEqual(out["score"], 88)
        self.assertEqual(out["via"], "direct")
        self.assertTrue(calls[0].endswith("/api/ip/lookup/9.9.9.9"))
        self.assertTrue(calls[0].startswith(purity.ONEIP_HOST))

    def test_回包ip不符直接丢弃(self):
        calls = []

        def get(url, timeout):
            calls.append(url)
            return {"ip": "8.8.8.8", "trust_score": 99}

        self.assertIsNone(purity.lookup("9.9.9.9", get=get))
        self.assertEqual(len(calls), 1, "回包不匹配不重试，重试也还是它自己的 IP")

    def test_失败重试一次(self):
        calls = []

        def get(url, timeout):
            calls.append(url)
            return None

        with mock.patch.object(purity.time, "sleep", lambda s: None):
            self.assertIsNone(purity.lookup("9.9.9.9", get=get))
        self.assertEqual(len(calls), 2)

    def test_空ip不查(self):
        calls = []
        self.assertIsNone(purity.lookup("  ", get=lambda u, t: calls.append(u) or {}))
        self.assertEqual(calls, [])

    def test_回包不是对象当失败(self):
        with mock.patch.object(purity.time, "sleep", lambda s: None):
            self.assertIsNone(purity.lookup("9.9.9.9", get=lambda u, t: []))


class CacheBase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "purity.json"
        for p in (mock.patch.object(purity, "CACHE", self.path),
                  mock.patch.object(purity, "ensure_dirs", lambda: None)):
            p.start()
            self.addCleanup(p.stop)


class CacheTest(CacheBase):
    def test_记住再读(self):
        purity.remember(rec("1.1.1.1", 70))
        self.assertEqual(purity.get("1.1.1.1")["score"], 70)
        self.assertTrue(self.path.exists())

    def test_过期的不出现(self):
        old = rec("1.1.1.1", 70, ts=time.time() - purity.CACHE_TTL - 5)
        purity._save({"1.1.1.1": old})
        self.assertEqual(purity.load(), {})

    def test_脏ts丢弃不抛错(self):
        purity._save({"1.1.1.1": {"score": 70}, "2.2.2.2": "junk", "3.3.3.3": rec("3.3.3.3", 50)})
        out = purity.load()
        self.assertEqual(list(out), ["3.3.3.3"])

    def test_缓存损坏先另存bad(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(purity.load(), {})
        self.assertTrue(self.path.with_name("purity.json.bad").exists())

    def test_写入时剔掉太旧的条目(self):
        purity._save({"1.1.1.1": rec("1.1.1.1", 70, ts=time.time() - purity.KEEP_TTL - 10),
                      "2.2.2.2": rec("2.2.2.2", 60)})
        purity.remember(rec("3.3.3.3", 55))
        keys = set(json.loads(self.path.read_text(encoding="utf-8")))
        self.assertEqual(keys, {"2.2.2.2", "3.3.3.3"})

    def test_clear(self):
        purity.remember(rec("1.1.1.1", 70))
        purity.clear()
        self.assertEqual(purity.load(), {})


class VerdictTest(CacheBase):
    def test_未知放行(self):
        out = purity.verdict("1.1.1.1", 60)
        self.assertTrue(out["known"] is False and out["ok"] is True)
        self.assertIn("放行", out["why"])

    def test_门槛关闭(self):
        out = purity.verdict("1.1.1.1", 0, rec("1.1.1.1", 10))
        self.assertTrue(out["ok"])
        self.assertIn("关闭", out["why"])

    def test_达标与不达标(self):
        self.assertTrue(purity.verdict("1.1.1.1", 60, rec("1.1.1.1", 60))["ok"])
        bad = purity.verdict("1.1.1.1", 60, rec("1.1.1.1", 59))
        self.assertFalse(bad["ok"])
        self.assertIn("59", bad["why"])
        self.assertIn("60", bad["why"])


class FilterPoolTest(CacheBase):
    def setUp(self):
        super().setUp()
        self.map = exitmap_of({"1.1.1.1": ["A", "B"], "2.2.2.2": ["C"], "3.3.3.3": ["D"]})

    def test_正常滤掉(self):
        recs = {"1.1.1.1": rec("1.1.1.1", 90), "2.2.2.2": rec("2.2.2.2", 20)}
        out = purity.filter_pool(["A", "B", "C"], self.map, 60, recs=recs)
        self.assertEqual(out["pool"], ["A", "B"])
        self.assertEqual(out["dropped"], [["C", "2.2.2.2", 20]])
        self.assertFalse(out["emptied"])

    def test_未知记录放行并记数(self):
        out = purity.filter_pool(["A", "C", "D"], self.map, 60,
                                 recs={"1.1.1.1": rec("1.1.1.1", 90)})
        self.assertEqual(out["pool"], ["A", "C", "D"])
        self.assertEqual(out["unknown"], 2)   # C 有 IP 没记录，D 有记录缺失都算未知
        self.assertEqual(out["dropped"], [])

    def test_画像里没有的节点算未知而不是丢弃(self):
        out = purity.filter_pool(["幽灵节点"], self.map, 60, recs={})
        self.assertEqual(out["pool"], ["幽灵节点"])
        self.assertEqual(out["unknown"], 1)

    def test_滤空不算数_保留原池(self):
        recs = {"1.1.1.1": rec("1.1.1.1", 10), "2.2.2.2": rec("2.2.2.2", 10)}
        out = purity.filter_pool(["A", "B", "C"], self.map, 60, recs=recs)
        self.assertEqual(out["pool"], ["A", "B", "C"])
        self.assertTrue(out["emptied"])
        self.assertEqual(len(out["dropped"]), 3)

    def test_空池(self):
        out = purity.filter_pool([], self.map, 60, recs={})
        self.assertEqual(out, {"pool": [], "dropped": [], "unknown": 0,
                               "floor": 60, "emptied": False})


class MeasureTest(CacheBase):
    def test_去重并跳过新鲜(self):
        purity.remember(rec("1.1.1.1", 70))
        calls = []

        def get(url, timeout):
            ip = url.rsplit("/", 1)[-1]
            calls.append(ip)
            return {"ip": ip, "trust_score": 66}

        out = purity.measure(["1.1.1.1", "1.1.1.1", "2.2.2.2"], get=get)
        self.assertEqual(out["ips"], 2)
        self.assertEqual(out["reused"], 1)
        self.assertEqual(out["scored"], 1)
        self.assertEqual(calls, ["2.2.2.2"])
        self.assertEqual(out["records"]["1.1.1.1"]["score"], 70)

    def test_force_重测(self):
        purity.remember(rec("1.1.1.1", 70))
        out = purity.measure(["1.1.1.1"], force=True,
                             get=lambda u, t: {"ip": "1.1.1.1", "trust_score": 44})
        self.assertEqual(out["scored"], 1)
        self.assertEqual(purity.get("1.1.1.1")["score"], 44)

    def test_失败记原因(self):
        with mock.patch.object(purity.time, "sleep", lambda s: None):
            out = purity.measure(["1.1.1.1"], get=lambda u, t: None)
        self.assertEqual(out["scored"], 0)
        self.assertIn("1.1.1.1", out["failed"])
        self.assertEqual(purity.load(), {})

    def test_封顶(self):
        with mock.patch.object(purity, "MAX_IPS", 2):
            out = purity.measure(["1.1.1.1", "2.2.2.2", "3.3.3.3"],
                                 get=lambda u, t: {"ip": u.rsplit("/", 1)[-1], "trust_score": 80})
        self.assertEqual(out["ips"], 2)

    def test_进度回调(self):
        seen = []
        purity.measure(["1.1.1.1", "2.2.2.2"],
                       get=lambda u, t: {"ip": u.rsplit("/", 1)[-1], "trust_score": 80},
                       on_progress=lambda d, n, ip: seen.append((d, n, ip)))
        self.assertEqual(seen, [(0, 2, "1.1.1.1"), (1, 2, "2.2.2.2")])

    def test_回调抛错不影响测量(self):
        def boom(d, n, ip):
            raise RuntimeError("ui broke")

        out = purity.measure(["1.1.1.1"],
                             get=lambda u, t: {"ip": "1.1.1.1", "trust_score": 80},
                             on_progress=boom)
        self.assertEqual(out["scored"], 1)


class SummaryTest(unittest.TestCase):
    def test_统计(self):
        now = time.time()
        recs = {"1.1.1.1": rec("1.1.1.1", 80, ts=now), "2.2.2.2": rec("2.2.2.2", 40, ts=now)}
        out = purity.summary(60, recs)
        self.assertEqual(out["scored"], 2)
        self.assertEqual(out["avg"], 60)
        self.assertEqual(out["below"], 1)
        self.assertEqual(out["floor"], 60)
        self.assertIsNone(out["unknown"])

    def test_空(self):
        out = purity.summary(60, {})
        self.assertEqual(out["scored"], 0)
        self.assertIsNone(out["avg"])
        self.assertIsNone(out["age_s"])


class ConfiggenGateTest(unittest.TestCase):
    """门槛接进组生成：这是「界面上那个数字真的管用」的证明。"""

    def setUp(self):
        self.map = exitmap_of({"1.1.1.1": ["A", "B"], "2.2.2.2": ["C"]})
        self.prof = {"id": "p1", "service": "anthropic", "enabled": True,
                     "locked_ip": "1.1.1.1", "bind_node": "B"}

    def test_滤掉脏出口后组还在(self):
        purity_map = {"1.1.1.1": rec("1.1.1.1", 90), "2.2.2.2": rec("2.2.2.2", 10)}
        groups, made = configgen._profile_groups(["A", "B", "C"], [self.prof], self.map,
                                                purity_map, 60)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["proxies"], ["B", "A"])   # bind_node 仍然打头
        self.assertEqual(made[0]["gate"]["floor"], 60)
        self.assertEqual(made[0]["gate"]["dropped"], [])

    def test_整池被挡时门槛让路(self):
        purity_map = {"1.1.1.1": rec("1.1.1.1", 10)}
        groups, made = configgen._profile_groups(["A", "B"], [self.prof], self.map,
                                                purity_map, 60)
        self.assertEqual(len(groups), 1)
        self.assertEqual(sorted(groups[0]["proxies"]), ["A", "B"])
        self.assertTrue(made[0]["gate"]["emptied"])
        self.assertEqual(len(made[0]["gate"]["dropped"]), 2)

    def test_档案自己的门槛优先(self):
        prof = dict(self.prof, purity_floor=95)
        purity_map = {"1.1.1.1": rec("1.1.1.1", 90)}
        groups, made = configgen._profile_groups(["A", "B"], [prof], self.map, purity_map, 60)
        self.assertEqual(made[0]["gate"]["floor"], 95)
        self.assertTrue(made[0]["gate"]["emptied"])

    def test_没有门槛数据时照旧建组(self):
        groups, made = configgen._profile_groups(["A", "B"], [self.prof], self.map, {}, 60)
        self.assertEqual(groups[0]["proxies"], ["B", "A"])
        self.assertEqual(made[0]["gate"]["unknown"], 2)
        self.assertFalse(made[0]["gate"]["emptied"])


class BuildIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.settings = {"mixed_port": 17991, "controller_port": 17992, "port_base": 17891,
                         "secret": "", "main_group": "出口", "purity_floor": 60}
        self.sub = {"proxies": [{"name": "A", "type": "ss", "server": "1.1.1.1", "port": 1,
                                 "cipher": "aes-128-gcm", "password": "x"},
                                {"name": "C", "type": "ss", "server": "2.2.2.2", "port": 2,
                                 "cipher": "aes-128-gcm", "password": "x"}]}
        self.map = exitmap_of({"1.1.1.1": ["A"], "2.2.2.2": ["C"]})

    def test_门槛不达标时组里没这个节点(self):
        prof = [{"id": "p1", "service": "anthropic", "enabled": True, "locked_ip": "2.2.2.2"}]
        purity_map = {"2.2.2.2": rec("2.2.2.2", 12)}
        cfg = configgen.build(self.sub, self.settings, prof, self.map, purity_map)
        group = [g for g in cfg["proxy-groups"] if g["name"] == "AI-p1"]
        self.assertEqual(len(group), 1)
        self.assertEqual(group[0]["proxies"], ["C"], "整池被挡要保留，不能让账号掉到主组")
        self.assertTrue(any(x["name"] == "ai-p1" for x in cfg["listeners"]))

    def test_达标时正常过滤(self):
        prof = [{"id": "p1", "service": "anthropic", "enabled": True, "locked_ip": "1.1.1.1"}]
        purity_map = {"1.1.1.1": rec("1.1.1.1", 88)}
        cfg = configgen.build(self.sub, self.settings, prof, self.map, purity_map)
        group = [g for g in cfg["proxy-groups"] if g["name"] == "AI-p1"][0]
        self.assertEqual(group["proxies"], ["A"])
        self.assertTrue(any("anthropic.com" in r for r in cfg["rules"]))


if __name__ == "__main__":
    unittest.main()
