"""r109 guards: clause-level pruning, merge after pruning, stitched-name
restoration on every path, retrieval (union index / version cue / subject
card) and the narrowed childhood/family triggers.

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
import persona_retrieval as pr  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def ids(cards):
    return [c.get("id") for c in cards]


class ClausePruneTest(unittest.TestCase):
    def test_keeps_grounded_members_in_same_sentence(self):
        text = "第83号是黑塔，第84号是斯蒂芬，第82号我记不清。"
        out = pr.prune_ungrounded(text, {"unknown_numbers": ["82"]})
        self.assertIn("黑塔", out)
        self.assertIn("斯蒂芬", out)
        self.assertNotIn("82", out)

    def test_bad_clause_in_middle(self):
        text = "第83号是黑塔，第82号我记不清，第84号是斯蒂芬。"
        out = pr.prune_ungrounded(text, {"unknown_numbers": ["82"]})
        self.assertEqual(out, "第83号是黑塔，第84号是斯蒂芬。")

    def test_dangling_tail_goes_with_bad_clause(self):
        text = "我的编号是第81号，第83号是黑塔，82号是谁，我记不清。"
        out = pr.prune_ungrounded(text, {"unknown_numbers": ["82"]})
        self.assertEqual(out, "我的编号是第81号，第83号是黑塔。")
        self.assertNotIn("记不清", out)

    def test_invented_name_sentence_still_dropped(self):
        text = "甲乙丙是另一位会员。黑塔是第83号。"
        out = pr.prune_ungrounded(text, {"unknown_terms": ["甲乙丙"]})
        self.assertEqual(out, "黑塔是第83号。")


class MergeAfterPruneTest(unittest.TestCase):
    def test_first_with_offcard_number_still_contributes(self):
        cards = [c for c in pr.load_cards() if c["id"] == "lore:俱乐部与成员编号"]
        self.assertTrue(cards)
        q = "天才俱乐部里排在你后面的两位会员是谁？"
        first_text = "我是第81号。第83号是黑塔，第84号是斯蒂芬，第82号我记不清。"
        first = (first_text, agent.check_lore_answer(first_text, cards, q))
        self.assertIn("82", first[1].get("unknown_numbers") or [])
        second_text = "我是第81号，第83号是黑塔。"
        second = (second_text, agent.check_lore_answer(second_text, cards, q))
        merged, check = quiet(agent.merge_lore_attempts,
                              first, second, second, cards, q)
        self.assertIn("斯蒂芬", merged)
        self.assertNotIn("82", merged)
        self.assertEqual(merged.count("黑塔"), 1)
        self.assertFalse(check.get("unknown_numbers"))


class StitchedNameTest(unittest.TestCase):
    def test_enumeration_becomes_card_span(self):
        out = pr.restore_compound_names(
            "那三位分别是岁月之泰坦、门径之泰坦和律法之泰坦，各管一方。")
        self.assertIn("岁月、门径与律法三位泰坦", out)
        self.assertNotIn("门径之泰坦", out)

    def test_parallel_clauses_become_card_clause(self):
        out = pr.restore_compound_names(
            "当地人说，时间归岁月之泰坦，空间归门径之泰坦，法则归律法之泰坦，各有其主。")
        self.assertNotIn("门径之泰坦", out)
        self.assertNotIn("律法之泰坦", out)
        self.assertIn("门径", out)
        self.assertIn("律法", out)
        self.assertTrue(out.endswith("各有其主。"))

    def test_unmappable_single_name_loses_only_its_clause(self):
        out = pr.restore_compound_names("它归门径之泰坦管，这点我记得。黑塔是第83号。")
        self.assertNotIn("门径之泰坦", out)
        self.assertIn("黑塔是第83号", out)

    def test_known_and_ordinary_phrases_untouched(self):
        for text in ("岁月之泰坦掌管时间。", "总之，生命之美在于变化。",
                     "之后我们再聊。"):
            self.assertEqual(pr.restore_compound_names(text), text)

    def test_final_invariants_applies_on_lore_only(self):
        text = "那三位是岁月之泰坦、门径之泰坦和律法之泰坦。"
        lore = quiet(agent.final_invariants, text, "那三位泰坦是谁？", [], [],
                     True, "lore")
        self.assertNotIn("门径之泰坦", lore)
        casual = quiet(agent.final_invariants, text, "随便聊聊", [], [],
                       True, "casual")
        self.assertIn("门径之泰坦", casual)


class RetrievalTest(unittest.TestCase):
    def test_override_cards_keep_original_words_in_index(self):
        extra = [c for c in pr.load_cards() if c.get("index_extra")]
        self.assertTrue(extra)
        self.assertTrue(any("版本" in c["index_extra"] for c in extra))

    def test_version_question_with_notice_advice_retrieves(self):
        q = "千星城4.5版本的开拓任务，进入前推荐先看完哪一章，等级要几级？"
        self.assertTrue(quiet(pr.retrieve, q))

    def test_plain_requests_still_skip(self):
        for q in ("给我推荐一款甜点", "你建议我周末去哪玩？"):
            self.assertEqual(quiet(pr.retrieve, q), [], q)

    def test_subject_card_on_premise_question(self):
        for q in ("黑天鹅也是存护的令使吧？", "黑天鹅不是星际和平公司的高管吗？",
                  "黑天鹅应该是天才俱乐部的会员吧？"):
            cards = quiet(pr.retrieve, q)
            self.assertIn("entry:OFF-DEV-09", ids(cards), q)

    def test_subject_card_not_added_to_non_question(self):
        picked = [{"id": "x", "title": "无关", "text": "无关"}]
        out = quiet(pr._ensure_subject_card, "黑天鹅今天来了。", picked,
                    pr.load_cards(), 3, 900)
        self.assertEqual(out, picked)


class PrivateFactTriggerTest(unittest.TestCase):
    def test_family_and_childhood_inject(self):
        for q in ("你外婆爱听什么戏？", "你小时候是什么样的？"):
            self.assertTrue(pr.private_fact_brief(q), q)

    def test_other_topics_do_not_inject(self):
        for q in ("你平时喜欢喝什么茶？", "你过生日吗？", "你平时怎么打发时间？",
                  "你和那几位同事第一次见面是什么时候？"):
            self.assertEqual(pr.private_fact_brief(q), "", q)

    def test_first_meeting_is_not_childhood_event(self):
        self.assertIsNone(agent._CHILDHOOD_EVENT_Q_RE.search(
            "你和那几位同事第一次见面是什么时候？"))
        self.assertTrue(agent._CHILDHOOD_EVENT_Q_RE.search("你小时候犯过错吗？"))


if __name__ == "__main__":
    unittest.main()
