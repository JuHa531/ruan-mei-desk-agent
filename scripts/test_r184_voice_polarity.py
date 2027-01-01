"""r184 W1–W4：态度句必须带「我」（撤回 r182 的近字面豁免）；说话层不得把「记不清」改成肯定的
有/没有，不得把别人的东西说成「我的」；日常/情绪/跳出角色/实用题草稿漏写态度时请 DS 重写一次草稿；
草稿提示禁止给往事加形容和能力说明式回避。例句均为编写自拟，不取自任何封存卷，也不照往届失败题改写。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import voice_stage as vs  # noqa: E402


class StanceNeedsWoTest(unittest.TestCase):
    S = "我认为种番茄最要紧的是光照足。"

    def test_imperative_restatement_fails(self):
        self.assertFalse(vs.stance_kept(self.S, "种番茄最要紧的是光照足。先找朝南的窗台。"))

    def test_with_wo_passes(self):
        self.assertTrue(vs.stance_kept(self.S, "我看种番茄，最要紧的还是光照足。朝南的窗台就好。"))

    def test_wo_inside_ziwo_does_not_count(self):
        st = "我认为面谈最看重的是自我认识。"
        self.assertFalse(vs.stance_kept(st, "面谈最看重的是自我认识。举一个实例。"))
        self.assertTrue(vs.stance_kept(st, "我看面谈最看重的是自我认识。举一个实例。"))

    def test_problems_flags_imperative(self):
        draft = "我认为种番茄最要紧的是光照足。先找朝南的窗台，再控制浇水。"
        codes = vs.problems("番茄怎么种", draft, "种番茄最要紧的是光照足。先找朝南窗台，再少浇水。",
                            stance=self.S)
        self.assertTrue(any(c.startswith("stance_lost") for c in codes))


class UnsureKeptTest(unittest.TestCase):
    D = "小时候有没有种过向日葵，我记不清了。"

    def test_unsure_to_denial_flagged(self):
        codes = vs.problems("你小时候种过向日葵吗", self.D, "小时候我没有种过向日葵。")
        self.assertIn("polarity:unsure", codes)

    def test_unsure_reworded_passes(self):
        for reply in ("向日葵么……小时候种没种过，我已经记不太清了。",
                      "小时候种没种过向日葵，我没什么印象了。"):
            self.assertNotIn("polarity:unsure", vs.problems("你小时候种过向日葵吗", self.D, reply))

    def test_no_unsure_in_draft_no_check(self):
        codes = vs.problems("你喜欢向日葵吗", "我喜欢向日葵。", "我是喜欢向日葵的。")
        self.assertNotIn("polarity:unsure", codes)

    def test_retry_note(self):
        self.assertIn("记不清", vs.retry_note(["polarity:unsure"]))


class OwnerChangedTest(unittest.TestCase):
    def test_other_owner_to_mine(self):
        draft = "那片温室是研究所的苗圃，我常去照看。"
        self.assertEqual(vs.owner_changed(draft, "那片温室是我的苗圃，我常去照看。"), ["苗圃"])
        codes = vs.problems("温室是谁的", draft, "那片温室是我的苗圃，我常去照看。")
        self.assertIn("owner:苗圃", codes)

    def test_owner_kept_passes(self):
        draft = "那片温室是研究所的苗圃，我常去照看。"
        self.assertEqual(vs.owner_changed(draft, "温室归研究所，是他们的苗圃；我常去照看。"), [])

    def test_my_family_counts_as_mine(self):
        self.assertEqual(vs.owner_changed("我家的花园不大。", "我的花园不大。"), [])
        self.assertEqual(vs.owner_changed("我们的花园不大。", "我的花园不大。"), [])

    def test_noun_not_in_draft_ignored(self):
        self.assertEqual(vs.owner_changed("今天天气不错。", "我的习惯是早起。"), [])

    def test_draft_already_mine(self):
        self.assertEqual(vs.owner_changed("这是我的苗圃，也是研究所的苗圃。", "我的苗圃。"), [])


class StanceRedraftTest(unittest.TestCase):
    def test_missing_for_required_kinds(self):
        for kind in ("casual", "emotional", "meta_ooc", "writing_request"):
            self.assertTrue(vs.stance_missing("态度：无\n内容：今天下雨。", kind), kind)

    def test_knowledge_kinds_never_missing(self):
        for kind in ("lore", "false_premise", "", None):
            self.assertFalse(vs.stance_missing("态度：无\n内容：答案是三。", kind))

    def test_stance_not_her_own_view_is_missing(self):
        self.assertTrue(vs.stance_missing("态度：难过是很自然的。\n内容：先休息。", "emotional"))
        self.assertFalse(vs.stance_missing("态度：难过是很自然的。\n内容：先休息。", "lore"))

    def test_present_stance_not_missing(self):
        self.assertFalse(vs.stance_missing("态度：我觉得雨天适合待在温室。\n内容：带伞。", "casual"))

    def test_unstructured_opening_wo_ok(self):
        self.assertFalse(vs.stance_missing("我觉得雨天适合待在温室。带伞。", "casual"))
        self.assertTrue(vs.stance_missing("雨天记得带伞。", "casual"))

    def test_nudge_text(self):
        self.assertIn("态度：", vs.STANCE_REDRAFT_NUDGE)
        self.assertNotIn("记录", vs.STANCE_REDRAFT_NUDGE)

    def test_server_no_longer_redrafts_for_stance(self):
        # r187: a missing stance line no longer sends the draft back to DS.
        src = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")
        self.assertNotIn("voice_stage.stance_missing(text, route_kind)", src)
        self.assertNotIn("voice_stage.STANCE_REDRAFT_NUDGE", src)


class DraftPromptR184Test(unittest.TestCase):
    P = vs.DRAFT_PROMPT

    def test_no_embellishing_past(self):
        self.assertIn("不给原句里的人、物、事添加形容、评价或原句没有的细节", self.P)

    def test_no_capability_statement(self):
        self.assertIn("能力说明", self.P)

    def test_view_without_lead_in_formula(self):
        self.assertNotIn("都必须写", self.P)
        self.assertIn("看法只说看法，不带原文没有的事实或评价", self.P)
        self.assertIn("不必另加看法", self.P)


if __name__ == "__main__":
    unittest.main()
