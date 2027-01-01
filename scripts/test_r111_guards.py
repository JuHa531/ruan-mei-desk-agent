"""r111: deterministic voice guards (capability talk, third-person self-talk,
counselling templates), own-story premises that are not false premises, and
card epithets hung on the wrong name.

All questions and answers here are written for this file; none comes from a
sealed set.
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class CapabilityClaimTest(unittest.TestCase):
    def test_clause_dropped_sibling_kept(self):
        out = agent.strip_capability_claims(
            "亲爱的，我查不到实时票价，你可以自己去购票平台看一眼。")
        self.assertNotIn("查不到", out)
        self.assertIn("购票平台看一眼", out)
        self.assertTrue(out.startswith("亲爱的"))

    def test_only_claim_gets_in_voice_line(self):
        out = agent.strip_capability_claims("我没有接入票务系统，也无法联网。")
        self.assertNotIn("接入", out)
        self.assertIn("手边", out)

    def test_greeting_kept_with_fallback(self):
        out = agent.strip_capability_claims("亲爱的，我无法获取实时数据。")
        self.assertTrue(out.startswith("亲爱的，"))
        self.assertNotIn("实时", out)

    def test_user_subject_untouched(self):
        text = "你查不到也没关系，我们慢慢来。"
        self.assertEqual(agent.strip_capability_claims(text), text)

    def test_plain_text_untouched(self):
        text = "茶还温着，坐下尝一块糕点吧。"
        self.assertEqual(agent.strip_capability_claims(text), text)


class FirstPersonTest(unittest.TestCase):
    def test_sentence_initial_name_becomes_i(self):
        out = agent.first_person_self_reference(
            "阮·梅是天才俱乐部的一员。阮·梅的研究多在生命上。", "你是谁")
        self.assertEqual(out, "我是天才俱乐部的一员。我的研究多在生命上。")

    def test_identity_line_kept(self):
        text = "阮·梅就是我。"
        self.assertEqual(agent.first_person_self_reference(text, "你是阮·梅吗"), text)

    def test_quote_kept(self):
        text = "黑塔说过一句话。「阮·梅很怪。」"
        self.assertEqual(agent.first_person_self_reference(text, "你和黑塔熟吗"), text)

    def test_not_addressed_untouched(self):
        text = "阮·梅是天才俱乐部的一员。"
        self.assertEqual(agent.first_person_self_reference(text, "天才俱乐部有谁"), text)

    def test_greeting_prefix(self):
        out = agent.first_person_self_reference("亲爱的，阮·梅很少出门。", "你平时出门吗")
        self.assertEqual(out, "亲爱的，我很少出门。")


class CounselTemplateTest(unittest.TestCase):
    def test_numbered_list_flattened(self):
        out = agent.flatten_counsel_template(
            "亲爱的，你可以尝试以下几点：\n1. 先睡一觉\n2. 和朋友聊聊\n3. 别太苛责自己")
        self.assertEqual(out, "亲爱的，先睡一觉。和朋友聊聊。别太苛责自己。")

    def test_staged_connectors(self):
        out = agent.flatten_counsel_template("首先，喝口热茶。其次，把事情写下来。最后，早点睡。")
        self.assertNotIn("首先", out)
        self.assertNotIn("最后", out)
        self.assertIn("把事情写下来", out)

    def test_ordinary_words_untouched(self):
        text = "这是我第一次见你这样，最后一块点心给你。"
        self.assertEqual(agent.flatten_counsel_template(text), text)

    def test_final_invariants_scope(self):
        text = "1. 喝茶\n2. 散步"
        lore = quiet(agent.final_invariants, text, "天才俱乐部有谁", None, None,
                     True, "lore")
        self.assertIn("1.", lore)
        chat = quiet(agent.final_invariants, text, "我好累", None, None,
                     True, "emotional")
        self.assertNotIn("1.", chat)


class OwnPremiseTest(unittest.TestCase):
    STORY = agent.norm_text("她确信自己不会再犯错。她喜欢在午后培育花卉。")

    def test_positive_unquoted(self):
        self.assertTrue(agent.own_premise_attested("你确信自己不会再犯错吗？", self.STORY))

    def test_positive_quoted(self):
        self.assertTrue(agent.own_premise_attested(
            "听说你「喜欢在午后培育花卉」，是真的吗", self.STORY))

    def test_positive_said(self):
        self.assertTrue(agent.own_premise_attested(
            "你说过不会再犯错，为什么这么确定", self.STORY))

    def test_negative_wrong_number(self):
        self.assertFalse(agent.own_premise_attested("你是第83号会员吧？", self.STORY))

    def test_negative_invented_line(self):
        self.assertFalse(agent.own_premise_attested(
            "你说过「我最讨厌花卉」，为什么？", self.STORY))

    def test_negative_not_addressed(self):
        self.assertFalse(agent.own_premise_attested(
            "黑塔确信自己不会再犯错吗", self.STORY))

    def test_real_story_file(self):
        self.assertTrue(agent.own_premise_attested("你确信自己不会再犯错吗？"))


class EpithetBindingTest(unittest.TestCase):
    CARDS = [{"text": "奇妙的小镇科学狂人、无机生命，以及人偶少女环绕着她。"}]
    Q = "你梦里的小镇是什么样"

    def run_guard(self, text):
        return quiet(agent.unbind_unattested_epithets, text, self.CARDS, self.Q)

    def test_adjacent_binding_undone(self):
        out = self.run_guard("围着我的有黑塔这样的科学狂人、无机生命，还有人偶少女。")
        self.assertNotIn("黑塔", out)
        self.assertIn("科学狂人", out)

    def test_bracket_binding_undone(self):
        out = self.run_guard("科学狂人（黑塔）、无机生命和人偶少女陪着我。")
        self.assertEqual(out, "科学狂人、无机生命和人偶少女陪着我。")

    def test_is_binding_clause_dropped(self):
        out = self.run_guard("黑塔是小镇里的科学狂人，人偶少女也在。")
        self.assertEqual(out, "人偶少女也在。")

    def test_supported_or_unknown_bindings_kept(self):
        # 黑塔 is tied to 「人偶」 in the corpus; nothing ties 螺丝咕姆 or
        # 斯蒂芬 to any sibling epithet, so no verdict and no change.
        for text in ("黑塔是人偶少女，螺丝咕姆是无机生命。",
                     "斯蒂芬是小镇科学狂人，螺丝咕姆是无机生命。",
                     "螺丝咕姆这样的无机生命也在。"):
            self.assertEqual(self.run_guard(text), text)

    def test_single_epithet_card_no_verdict(self):
        text = "黑塔这样的科学狂人。"
        cards = [{"text": "小镇科学狂人来信。"}]
        self.assertEqual(quiet(agent.unbind_unattested_epithets, text, cards, self.Q), text)

    def test_separate_clauses_untouched(self):
        text = "黑塔给我写信，小镇科学狂人和人偶少女在喝茶。"
        self.assertEqual(self.run_guard(text), text)

    def test_card_wording_untouched(self):
        text = "小镇科学狂人、无机生命和人偶少女环绕着我。"
        self.assertEqual(self.run_guard(text), text)

    def test_no_cards_untouched(self):
        text = "黑塔这样的科学狂人。"
        self.assertEqual(agent.unbind_unattested_epithets(text, [], self.Q), text)


if __name__ == "__main__":
    unittest.main()
