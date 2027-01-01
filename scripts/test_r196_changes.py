# -*- coding: utf-8 -*-
"""r196: generic draft / reply checks (P1–P5).  Behaviour only, no prompt wording."""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import draft_checks as dc  # noqa: E402
import family_anchor as fa  # noqa: E402
import voice_stage as vs  # noqa: E402

with redirect_stdout(io.StringIO()):
    import agent_server as app  # noqa: E402


class SelfTakeoverTest(unittest.TestCase):
    """P1: another person's thing or act said as 「我…」."""

    def test_owner_verb_swapped_to_me(self):
        draft = "那座工坊最初用来摆放景元收藏的古剑，后来改成了讲武堂。"
        reply = "最初是用来摆放我收藏的古剑，后来才改成讲武堂。"
        self.assertEqual(dc.self_takeover("景元的工坊起初做什么？", draft, reply, ["景元"]),
                         ["景元"])

    def test_name_kept_is_fine(self):
        draft = "那座工坊最初用来摆放景元收藏的古剑，后来改成了讲武堂。"
        reply = "起初摆的是景元收藏的古剑，后来改成了讲武堂。"
        self.assertEqual(dc.self_takeover("", draft, reply, ["景元"]), [])

    def test_pronoun_back_reference_is_fine(self):
        draft = "那座工坊最初用来摆放景元收藏的古剑，后来改成了讲武堂。"
        reply = "最初摆的是他收藏的古剑，我后来听说改成了讲武堂。"
        self.assertEqual(dc.self_takeover("", draft, reply, ["景元"]), [])

    def test_draft_sentence_with_me_skipped(self):
        draft = "景元请我去看那批古剑。"
        reply = "我去看过那批古剑，是受了邀请。"
        self.assertEqual(dc.self_takeover("", draft, reply, ["景元"]), [])

    def test_problems_reports_swap_even_when_name_in_question(self):
        q = "景元那座工坊，起初是做什么的？"
        draft = "那座工坊最初用来摆放景元收藏的古剑，后来改成了讲武堂。"
        reply = "最初是用来摆放我收藏的古剑，后来才改成讲武堂。"
        codes = vs.problems(q, draft, reply, known=["景元"])
        self.assertIn("person_swap:景元", codes)


class FamilyLinesTest(unittest.TestCase):
    """P2: a family question with a topic sends the lines on that topic."""

    STORY = [
        "母亲在实验室里教她辨认细胞。",
        "母亲与父亲时常争执。",
        "她是一个安静的孩子。",
        "母亲带她走过漫长的雪原，她走累了也不肯停。",
        "她蹲下来看雪里的苔藓。",
        "父亲的手很大，总是暖的。",
    ]

    def test_topic_question_drops_kin_only_lines(self):
        got = fa.select_lines("母亲带你走雪原的时候，你走累了怎么办？", self.STORY)
        self.assertIn(self.STORY[3], got)
        self.assertIn(self.STORY[4], got)  # continuation of the scene
        self.assertNotIn(self.STORY[1], got)
        self.assertNotIn(self.STORY[5], got)

    def test_open_question_unchanged(self):
        got = fa.select_lines("说说你母亲吧。", self.STORY)
        self.assertIn(self.STORY[0], got)
        self.assertIn(self.STORY[1], got)

    def test_portrait_question_is_open(self):
        got = fa.select_lines("你母亲是个怎样的人？", self.STORY)
        self.assertIn(self.STORY[0], got)
        self.assertIn(self.STORY[3], got)

    def test_no_topic_hit_falls_back_to_kin_lines(self):
        got = fa.select_lines("你母亲喜欢吃甜点吗？", self.STORY)
        self.assertIn(self.STORY[0], got)

    def test_strictness_widened_to_story_words(self):
        story = ["母亲常给她买糖。", "再大些，母亲便严苛要求她。", "父亲很少说话。"]
        got = fa.select_lines("母亲对你管得紧吗？", story)
        self.assertEqual(list(got), [story[1]])

    def test_both_parents_line_matches_parents_question(self):
        story = fa.story_sentences(app.RUANMEI_STORY_FILE)
        both = [x for x in story if "母亲与父亲" in x]
        self.assertTrue(both)
        got = fa.select_lines("你爸妈平时相处得怎么样？", story)
        self.assertIn(both[0], got)


class FamilyAddedTest(unittest.TestCase):
    """P3: traits of a relative the sent lines do not have."""

    def test_trait_not_in_lines(self):
        self.assertEqual(dc.family_added("母亲严吗？", "母亲那时还很温和，后来变得严苛。",
                                         ["母亲便严苛要求她。"]), ["温和"])

    def test_trait_in_lines_or_question_ok(self):
        self.assertEqual(dc.family_added("母亲温和吗？", "母亲那时很温和。", []), [])
        self.assertEqual(dc.family_added("", "母亲很耐心。", ["母亲很耐心地等她。"]), [])

    def test_sentence_without_relative_ignored(self):
        self.assertEqual(dc.family_added("", "我那时很孤独。", []), [])

    def test_structure_hits_family_only_on_family_turns(self):
        draft = "母亲那时还很温和。"
        self.assertEqual(dc.structure_hits("", draft, family=False), [])
        self.assertEqual(dc.structure_hits("", draft, family=True, source_lines=[]),
                         [("family", ["温和"])])


class PracticalTest(unittest.TestCase):
    """P4: long or listed how-to / science drafts."""

    LIST = "态度：我觉得先想清楚再动手。\n内容：\n1. 猫砂盆和猫砂\n2. 猫粮和水碗\n3. 猫抓板\n4. 航空箱"

    def test_list_is_overlong(self):
        self.assertTrue(dc.practical_overlong(self.LIST))

    def test_short_prose_ok(self):
        self.assertFalse(dc.practical_overlong("先想清楚能不能照顾它十几年。猫砂和猫粮先备上。"))

    def test_measured_values_overlong(self):
        self.assertTrue(dc.practical_overlong("冰比水轻。密度约0.9 g/cm³，4℃时水最密。"))
        self.assertFalse(dc.practical_overlong("冰比水轻。水在4℃时最密。"))

    def test_four_sentences_overlong(self):
        self.assertTrue(dc.practical_overlong("甲。乙二。丙三。丁四。"))

    def test_trim_keeps_whole_sentences_only(self):
        out = dc.trim_practical(self.LIST)
        self.assertTrue(out.startswith("态度：我觉得先想清楚再动手。"))
        self.assertIn("猫抓板。", out)
        self.assertNotIn("航空箱", out)
        self.assertNotRegex(out, r"\d\.")
        draft = "养猫要有耐心。第一句话。第二句话。第三句话。第四句话。"
        trimmed = dc.trim_practical(draft)
        self.assertEqual(trimmed, "养猫要有耐心。第一句话。第二句话。")
        self.assertTrue(trimmed.endswith("。"))

    def test_only_science_howto_and_not_knowledge(self):
        long = "这件事不难。" + "一句话说明。" * 5
        self.assertEqual(dc.structure_hits("", long, "howto", "casual"), [("practical", None)])
        self.assertEqual(dc.structure_hits("", long, "howto", "lore"), [])
        self.assertEqual(dc.structure_hits("", long, "comfort", "casual"), [])
        self.assertEqual(dc.structure_nudge([("practical", None)]), dc.PRACTICAL_NUDGE)

    def test_app_wrapper_routes_categories(self):
        q = "第一次养猫，家里要提前准备哪些东西？"
        self.assertEqual(app.draft_structure_hits(q, self.LIST, "casual"),
                         [("practical", None)])
        self.assertEqual(app.draft_structure_hits(q, "先想清楚。猫砂备上。", "casual"), [])


class DenialOpenTest(unittest.TestCase):
    """P5: 「X不是Y」 after a remark that asks nothing is not a premise denial."""

    def test_statement_not_denial(self):
        self.assertFalse(vs.denial_open("今天特别想你，就想来说几句话。",
                                        "被人惦记着不是负担，想说就说。"))
        codes = vs.problems("今天特别想你，就想来说几句话。", "被人惦记着不是负担，想说就说。",
                            "被惦记着是件好事，想说就说吧。")
        self.assertNotIn("polarity", codes)

    def test_real_denials_still_checked(self):
        self.assertTrue(vs.denial_open("罗浮的将军是彦卿吧？", "不是。罗浮的将军是景元。"))
        self.assertTrue(vs.denial_open("罗浮的将军是彦卿吧？", "彦卿不是将军，将军是景元。"))
        self.assertTrue(vs.denial_open("你是公司训练的", "没有这回事，我就是我。"))
        codes = vs.problems("罗浮的将军是彦卿吧？", "不是。罗浮的将军是景元。",
                            "罗浮的将军是景元。")
        self.assertIn("polarity", codes)


if __name__ == "__main__":
    unittest.main()
