# -*- coding: utf-8 -*-
"""r198: generic draft checks — source talk (refusal moved to r201), and the
opinion-question gate on own-story cards.  Behaviour only, no prompt wording.
Examples are made up here; none comes from the devset or a sealed set."""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import draft_checks as dc  # noqa: E402
import offdomain_voice as ov  # noqa: E402
import voice_stage as vs  # noqa: E402

with redirect_stdout(io.StringIO()):
    import agent_server as app  # noqa: E402


class SourceTalkTest(unittest.TestCase):
    def test_archive_words_flagged(self):
        draft = "是一场风暴。那座港口的年表记载风暴之后才建了灯塔，灯塔由谁出资，那段年表没有交代。"
        words = dc.source_talk(draft, "那座港口遭过什么灾？")
        self.assertIn("年表", words)
        self.assertIn("记载", words)
        self.assertTrue(any("交代" in w for w in words))

    def test_word_used_by_question_is_not_flagged(self):
        self.assertEqual(dc.source_talk("年表上先有风暴，后有灯塔。", "港口年表里先有什么？"), [])

    def test_plain_speech_not_flagged(self):
        for draft in ("我翻过不少资料，也做过实验。", "这件事我不清楚。",
                      "他没向任何人交代去向。", "背单词要隔天复习。"):
            self.assertEqual(dc.source_talk(draft, "随便问问"), [], draft)

    def test_structure_hits_on_any_turn(self):
        draft = "那座塔的建造者，记载里只写了一个姓氏。"
        for kind in ("lore", "false_premise", "casual", ""):
            hits = dc.structure_hits("塔是谁建的？", draft, "", kind)
            self.assertIn("source", [r for r, _ in hits], kind)
        self.assertTrue(dc.structure_nudge([("source", ["记载"])]))

    def test_reply_leak_check_covers_chronicle(self):
        self.assertTrue(vs._LEAK_RE.search("那段年表上没写。"))


class RefusalAlternativesTest(unittest.TestCase):
    """r201: the r198 phrase lists are gone; harmful drafts are cut to two
    sentences instead (see scripts/test_r201_changes.py)."""

    def test_phrase_list_functions_removed(self):
        self.assertFalse(hasattr(dc, "refusal_alternatives"))
        self.assertFalse(hasattr(dc, "trim_refusal"))


class OpinionGateTest(unittest.TestCase):
    def test_opinion_about_others(self):
        for q in ("你怎么看那些拼命攒钱的人？", "你觉得熬夜工作值得吗？", "如何评价那种只看结果的做法？"):
            self.assertTrue(ov.opinion_not_own_past(q), q)

    def test_own_past_or_family_kept(self):
        for q in ("你怎么看你小时候住的地方？", "你觉得你母亲严不严？", "你怎么看自己当年的选择？",
                  "你觉得家里人懂你吗？", "你怎么看待从前的那次远行？"):
            self.assertFalse(ov.opinion_not_own_past(q), q)

    def test_not_opinion(self):
        self.assertFalse(ov.opinion_not_own_past("你小时候喜欢吃什么？"))

    def test_app_uses_gate(self):
        self.assertIs(app.opinion_not_own_past, ov.opinion_not_own_past)


if __name__ == "__main__":
    unittest.main()
