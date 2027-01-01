# -*- coding: utf-8 -*-
"""r206: a question on how a relative died is matched to the funeral scene
(generic death lexicon, both in story-line selection and in the 「记不清」
tail check), and a second sentence that only repeats 「记不清/没印象」 is
dropped.  Behaviour only; examples are made up, none from the devset or a
sealed set."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import draft_checks as dc  # noqa: E402
import family_anchor as fa  # noqa: E402

STORY = [
    "在童年时代，母亲就教她认识星图。",
    "外婆满头银发；父亲的手掌很大。",
    "母亲与父亲感情很好，但他们常常拌嘴。",
    "再大些时候，母亲带她去雪原采样。",
    "在父母的葬礼上，她穿一身黑衣。",
    "她没有哭。",
]
SOURCE = "\n".join(STORY)


class DeathLexicon(unittest.TestCase):
    def test_widen_on_death_wording(self):
        for q in ("你父母是怎么去世的？", "你母亲最后是怎样离开的？", "外婆不在了吗？"):
            self.assertIn("葬礼", fa.topic_widen(q), q)

    def test_leaving_home_is_not_death(self):
        for q in ("你离开家的时候多大？", "你离开母亲去求学了吗？"):
            self.assertEqual(fa.topic_widen(q), [], q)

    def test_selection_sends_funeral_scene(self):
        sel = fa.select_lines("你的父母最后是怎样离开的？", STORY)
        self.assertFalse(sel.unmatched)
        self.assertIn(STORY[4], list(sel))
        self.assertNotIn(STORY[3], list(sel))

    def test_tail_keeps_funeral_sentence(self):
        text = "他们是怎样离开的，我记不清了。在父母的葬礼上，我穿一身黑衣。"
        out, dropped = dc.unsure_tail("你的父母最后是怎样离开的？", text, SOURCE)
        self.assertEqual(dropped, [])
        self.assertEqual(out, text)

    def test_tail_still_drops_unrelated_scene(self):
        text = "他们是怎样离开的，我记不清了。再大些时候，母亲带我去雪原采样。"
        out, dropped = dc.unsure_tail("你的父母最后是怎样离开的？", text, SOURCE)
        self.assertEqual(len(dropped), 1)
        self.assertNotIn("雪原", out)


class RepeatedGap(unittest.TestCase):
    def test_second_gap_sentence_dropped(self):
        out, dropped = dc.unsure_tail(
            "你父亲会做饭吗？", "父亲会不会做饭，我记不清了。这件事我也确实没有印象。", "")
        self.assertEqual(out, "父亲会不会做饭，我记不清了。")
        self.assertEqual(len(dropped), 1)

    def test_gap_sentence_with_content_kept(self):
        for text in ("我记不清了。外婆后来记不得我的名字，她一直看着屏幕。",
                     "我记不清了。不过我记得他的手掌很大。"):
            out, dropped = dc.unsure_tail("你外婆呢？", text, "")
            self.assertEqual(dropped, [], text)

    def test_single_gap_untouched(self):
        self.assertEqual(dc.unsure_tail("你父亲会做饭吗？", "我记不清了。", ""),
                         ("我记不清了。", []))


if __name__ == "__main__":
    unittest.main()
