"""节点名清洗：国旗不进配置，撞名不炸内核。"""
import unittest

from moor import subscription


class StripDecorationTest(unittest.TestCase):
    def test_flag_and_zwj_removed(self):
        self.assertEqual(
            subscription.strip_decoration("🇸🇬新加坡01-0.1倍 | 电信联通推荐"),
            "新加坡01-0.1倍 | 电信联通推荐",
        )

    def test_england_tag_flag_removed(self):
        self.assertEqual(subscription.strip_decoration("🏴󠁧󠁢󠁥󠁮󠁧󠁿伦敦 01"), "伦敦 01")

    def test_plain_name_untouched(self):
        self.assertEqual(subscription.strip_decoration("AWS新加坡01"), "AWS新加坡01")

    def test_blank_and_edges(self):
        self.assertEqual(subscription.strip_decoration("  | 🇯🇵 东京02  "), "东京02")


class NormalizeNameTest(unittest.TestCase):
    def _cfg(self, *names):
        return {"proxies": [
            {"name": n, "type": "ss", "server": "1.2.3.4", "port": 8388, "cipher": "aes-128-gcm", "password": "x"}
            for n in names
        ]}

    def test_names_stored_without_flags(self):
        sub = subscription.normalize(self._cfg("🇸🇬新加坡01", "🇯🇵东京02"))
        self.assertEqual([p["name"] for p in sub["proxies"]], ["新加坡01", "东京02"])

    def test_collision_after_strip_gets_suffix(self):
        sub = subscription.normalize(self._cfg("🇸🇬新加坡01", "🇯🇵新加坡01"))
        self.assertEqual([p["name"] for p in sub["proxies"]], ["新加坡01", "新加坡01 #2"])

    def test_info_nodes_still_dropped(self):
        sub = subscription.normalize(self._cfg("🇭🇰使用的设备过多", "🇸🇬新加坡01"))
        self.assertEqual([p["name"] for p in sub["proxies"]], ["新加坡01"])

    def test_all_info_raises(self):
        with self.assertRaises(subscription.SubscriptionError):
            subscription.normalize(self._cfg("🇭🇰使用的设备过多"))


if __name__ == "__main__":
    unittest.main()
