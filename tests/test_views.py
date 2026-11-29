"""两档视图：简单档给结论，专业档给依据 —— 用源码断言钉住这个分工。

前端没有可 import 的模块，所以这里读 app.js / app.css / i18n.js 的源文本：
断言不是「有这几个字」，而是「这个分支在、这个顺序在、这个字段只在专业档出现」。
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")
I18N = (ROOT / "ui" / "i18n.js").read_text(encoding="utf-8")


def body(name: str, nxt: str) -> str:
    """抠出一个函数的源码体（从 function name 到下一个 function）。"""
    start = APP.index("function " + name)
    end = APP.index("function " + nxt, start)
    return APP[start:end]


class HelpersTest(unittest.TestCase):
    def test_mode_switch_exists(self):
        self.assertIn("const isPro = () => view === 'pro';", APP)
        self.assertIn("function viewNote()", APP)

    def test_view_note_differs_by_mode(self):
        note = body("viewNote", "nextStep")
        self.assertIn("专业：端口、节点池、纯净度、分锁、自洽分项全摊开", note)
        self.assertIn("简单：只留状态和下一步，技术细节在「专业」里", note)

    def test_next_step_order_follows_dependencies(self):
        nx = body("nextStep", "nextCard")
        order = ["!sub.nodes", "!em.exists", "!k.running", "!p.locked_ip",
                 "gate.emptied", "p.pool <= 1", "p.drift_30d"]
        pos = [nx.index(tok) for tok in order]
        self.assertEqual(pos, sorted(pos), "nextStep 的顺序必须是从零到能跑的前置依赖")

    def test_next_card_offers_a_button_unless_it_points_at_detail(self):
        card = body("nextCard", "toast") if "function toast" in APP else APP[APP.index("function nextCard"):]
        self.assertIn("下一步", card)
        self.assertIn("n.act === 'open'", card)
        self.assertIn("data-act=", card)


class SimpleModeTest(unittest.TestCase):
    def test_card_ends_with_next_step_and_hides_lock_count(self):
        card = body("card", "proTable")
        self.assertIn("nextStep(p)", card)
        self.assertIn('class="nextRow"', card)
        self.assertNotIn("分锁 ", card, "简单档的卡不该出现分锁数量")

    def test_overview_hides_technical_pills_in_simple_mode(self):
        ov = body("overview", "addCard")
        self.assertIn("if (isPro()) {", ov)
        pro = ov[ov.index("if (isPro()) {"):]
        self.assertIn("纯净度均值", pro)
        self.assertIn("订阅</span>", pro)
        # 前三条 pill 在 isPro() 之前压进去，简单档也看得到
        head = ov[:ov.index("if (isPro()) {")]
        self.assertIn("内核运行中", head)
        self.assertIn("当前出口", head)


class ProModeTest(unittest.TestCase):
    def test_table_has_comparable_columns(self):
        tb = body("proTable", "emptyState")
        for col in ["账号", "服务", "端口", "出口", "地区", "池", "纯净度", "分锁", "漂移", "状态"]:
            self.assertIn("<th>" + col + "</th>", tb)
        self.assertIn("kept + '/' + total", tb)
        self.assertIn("<tfoot>", tb)

    def test_table_footer_counts_and_floor_drops(self):
        tb = body("proTable", "emptyState")
        self.assertIn("个账号 · ", tb)
        self.assertIn("门槛挡掉", tb)


class DetailModeTest(unittest.TestCase):
    def test_simple_detail_shows_next_card_and_hides_consistency(self):
        d = body("viewDetail", "viewExits")
        self.assertIn("(isPro() ? '' : nextCard(p, true))", d)
        self.assertIn("(isPro() ? group('环境', consistRows) : '')", d)
        self.assertIn("(isPro() ? serviceLockGroup(p) : '')", d)

    def test_simple_detail_points_at_pro_for_locks(self):
        d = body("viewDetail", "viewExits")
        self.assertIn("' 个服务走了别的出口 —— 在「专业」里改</span>'", d)

    def test_pro_detail_keeps_evidence_rows(self):
        d = body("viewDetail", "viewExits")
        self.assertIn("isPro() ? row('判定依据'", d)
        self.assertIn("isPro() ? row('绑定节点'", d)


class ExitsModeTest(unittest.TestCase):
    def test_exits_page_is_density_aware(self):
        v = body("viewExits", "autostartRow")
        self.assertIn("const pro = isPro();", v)
        self.assertIn("const span = pro ? 5 : 4;", v)
        self.assertIn("(pro ? '<div><b>' + (m.nodes_ok || 0)", v)


class StyleTest(unittest.TestCase):
    def test_css_has_mode_styles(self):
        for sel in [".modeNote{", ".card .nextRow{", ".nextCard{", ".table.pro{",
                    ".table tfoot td{"]:
            self.assertIn(sel, CSS)

    def test_english_covers_the_new_sentences(self):
        for key in ["下一步", "简单：只留状态和下一步，技术细节在「专业」里",
                    "专业：端口、节点池、纯净度、分锁、自洽分项全摊开",
                    "还没系泊 —— 挑一个出口锁住，之后换节点不换 IP",
                    "这个出口没有同 IP 的备选节点 —— 掉线就等于换 IP"]:
            self.assertIn('"' + key + '"', I18N)
        self.assertIn("drift(s) in 30 days", I18N)
        self.assertIn("more node(s) in this exit", I18N)


class DispatchTest(unittest.TestCase):
    def test_kernel_action_is_wired(self):
        self.assertIn("else if (a === 'kernel') act(() => post('/api/kernel', { on: true })", APP)

    def test_view_switch_keeps_going_back_to_list(self):
        self.assertIn("if (route === 'detail') go('accounts'); else render();", APP)


if __name__ == "__main__":
    unittest.main()
