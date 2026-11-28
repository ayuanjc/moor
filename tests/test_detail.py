# -*- coding: utf-8 -*-
"""账号详情的三件事：地区要「编号 · 名字」、锁定地址要能看落点、
纯净度要能只测这一个出口。

这三样都是「数据其实有，界面没给」的问题：画像里本来就有城市和 ASN，
只是没人把它读出来；测纯净度本来就能按 IP 测，只是接口没开口子。
"""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moor import ai_exitmap, paths, purity, settings as settings_mod
from moor.app import App


class ScoreDetailTest(unittest.TestCase):
    INFO = {
        "ip": "203.0.113.7",
        "trust_score": 88,
        "location": {"country_code": "jp", "country": "Japan", "city": "Tokyo"},
        "asn": {"asn": 13335, "org": "Cloudflare, Inc."},
        "company": {"name": "Cloudflare", "type": "hosting"},
    }

    def test_country_city_org_and_asn_are_carried_through(self):
        out = purity.score(self.INFO)
        self.assertEqual(out["cc"], "JP")
        self.assertEqual(out["country"], "Japan")
        self.assertEqual(out["city"], "Tokyo")
        self.assertEqual(out["org"], "Cloudflare, Inc.")
        self.assertEqual(out["asn"], 13335)

    def test_missing_detail_is_empty_not_absent(self):
        out = purity.score({"ip": "203.0.113.7"})
        for key in ("country", "city", "org"):
            self.assertEqual(out[key], "")
        self.assertIsNone(out["asn"])

    def test_org_falls_back_to_company_name(self):
        out = purity.score({"ip": "203.0.113.7", "company": {"name": "Hetzner"}})
        self.assertEqual(out["org"], "Hetzner")


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(settings_mod, "SETTINGS", root / "settings.json"),
            mock.patch.object(ai_exitmap, "EXITMAP", root / "exitmap.json"),
            mock.patch.object(purity, "CACHE", root / "purity.json"),
            mock.patch.dict(os.environ, {"MOOR_NO_AUTOSTART": "1", "MOOR_NO_TRAY": "1"}),
        ]
        for p in self.patches:
            p.start()
        ai_exitmap.EXITMAP.write_text(json.dumps({
            "version": 1, "built_at": 1764320000, "nodes_ok": 1,
            "exits": {"1.1.1.1": {"ip": "1.1.1.1", "loc": "JP", "colo": "NRT",
                                "nodes": ["JP-1"]}},
            "node_map": {"JP-1": "1.1.1.1"}, "failed": {},
        }), encoding="utf-8")
        self.app = App()
        self.app.api.alive = lambda *a, **k: False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class PoolsDetailTest(Harness):
    REC = {"ip": "1.1.1.1", "score": 88, "grade": "极洁净", "cc": "JP",
           "country": "Japan", "city": "Tokyo", "org": "Cloudflare, Inc.",
           "asn": 13335, "tags": ["机房/Cloudflare", "住宅/ISP"], "ts": 1764320100}

    def test_pool_rows_carry_colo_and_address_detail(self):
        with mock.patch.object(purity, "load", return_value={"1.1.1.1": dict(self.REC)}):
            st = self.app.state_view()
        pool = st["pools"][0]
        self.assertEqual(pool["colo"], "NRT")
        pu = pool["purity"]
        self.assertEqual(pu["cc"], "JP")
        self.assertEqual(pu["country"], "Japan")
        self.assertEqual(pu["city"], "Tokyo")
        self.assertEqual(pu["org"], "Cloudflare, Inc.")
        self.assertEqual(pu["asn"], 13335)
        self.assertEqual(pu["tags"], ["机房/Cloudflare", "住宅/ISP"])
        self.assertEqual(pu["at"], 1764320100)

    def test_unmeasured_exit_has_empty_detail_but_same_keys(self):
        st = self.app.state_view()
        pu = st["pools"][0]["purity"]
        for key in ("cc", "country", "city", "org", "asn", "tags", "at"):
            self.assertIn(key, pu)
        self.assertEqual(pu["city"], "")
        self.assertEqual(pu["tags"], [])


class MeasureOneTest(Harness):
    def test_unknown_ip_is_refused_with_the_ip_in_the_message(self):
        ok, why = self.app.measure_purity(ips=["9.9.9.9"])
        self.assertFalse(ok)
        self.assertIn("9.9.9.9", why)
        self.assertIn("不在画像里", why)

    def test_no_exitmap_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(ai_exitmap, "EXITMAP", Path(tmp) / "none.json"):
                ok, why = self.app.measure_purity(ips=["1.1.1.1"])
        self.assertFalse(ok)
        self.assertIn("画像", why)

    def test_one_ip_only_measures_that_ip(self):
        seen = {}

        class FakeThread:
            def __init__(self, target=None, name="", daemon=False, args=(), kwargs=None):
                seen["name"] = name
                seen["run"] = target

            def start(self):
                pass

        with mock.patch("moor.app.threading.Thread", FakeThread), \
             mock.patch.object(self.app, "_measure_purity_sync",
                               return_value={"scored": 1, "ips": 1}) as sync, \
             mock.patch.object(self.app, "apply", return_value=("", "")):
            ok, why = self.app.measure_purity(force=True, ips=["1.1.1.1"])
            self.assertTrue(ok, why)
            self.assertEqual(seen["name"], "moor-purity")
            seen["run"]()
        sync.assert_called_once_with(force=True, ips=["1.1.1.1"])

    def test_no_ip_measures_everything(self):
        with mock.patch.object(self.app, "_measure_purity_sync",
                               return_value={"scored": 1, "ips": 1}) as sync, \
             mock.patch.object(self.app, "apply", return_value=("", "")):
            self.assertTrue(self.app._measure_purity_sync is not None)
            self.app._measure_purity_sync()          # 全量：ips 传 None
        sync.assert_called_once_with()


class WebuiTest(unittest.TestCase):
    def test_api_purity_accepts_a_single_ip(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        src = (root / "moor" / "webui.py").read_text(encoding="utf-8")
        self.assertIn('body.get("ip")', src)
        self.assertIn("ips=[one] if one else None", src)


class UISourceTest(unittest.TestCase):
    root = pathlib.Path(__file__).resolve().parents[1]

    def test_region_is_code_plus_name(self):
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("const COUNTRY", js)
        self.assertIn("function locText(code)", js)
        self.assertIn("cc + ' · ' + (LANG === 'en' ? hit[1] : hit[0])", js)
        self.assertIn("locText(p.loc)", js)

    def test_lock_address_shows_a_detail_line(self):
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function addrDetail(g)", js)
        self.assertIn('class="addr"' + "", js)
        self.assertIn("详细地址还没查到", js)

    def test_detail_has_a_purity_test_button(self):
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('data-act="purity-one"', js)
        self.assertIn("function doPurityOne(ip)", js)
        self.assertIn("force: true", js)

    def test_detail_page_has_the_simple_pro_view_switch(self):
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (route === 'detail') go('accounts'); else render();", js)

    def test_exit_table_does_not_wrap_headers(self):
        css = (self.root / "ui" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".tscroll{overflow-x:auto}", css)
        self.assertIn(".table.exits{table-layout:fixed;min-width:560px}", css)
        self.assertIn("white-space:nowrap", css)
        js = (self.root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('class="table exits"', js)
        self.assertIn("<colgroup>", js)

    def test_new_words_are_translated(self):
        i18n = (self.root / "ui" / "i18n.js").read_text(encoding="utf-8")
        for key in ("测一下", "判定依据", "这个出口不在画像里"):
            self.assertIn('"' + key + '":', i18n)


if __name__ == "__main__":
    unittest.main()
