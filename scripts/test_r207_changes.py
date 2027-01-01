"""r207: narrower death wording (Q1), fewer family lines (Q2), gap repeat keeps questions (Q3)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import draft_checks as dc  # noqa: E402
import family_anchor as fa  # noqa: E402

STORY = os.path.join(ROOT, "data", "阮梅角色故事.md")


class DeathWording(unittest.TestCase):
    def test_death_questions_widen(self):
        for q in ("你父亲是怎么走的？", "你父母最后是怎样离开的？", "你外婆不在了以后你怎么样？",
                  "她是怎么死的？", "父母离开人世那年呢", "你父母去世的时候你多大？"):
            self.assertTrue(fa.topic_widen(q), q)

    def test_not_death(self):
        for q in ("你母亲为什么离开了那间研究所？", "你父亲当年怎么离开的家乡？",
                  "你小时候被父亲骂得半死吗？", "死海是什么", "你走了以后实验室谁管？",
                  "你为什么离开那座城市？", "累死了，陪我聊聊", "你怎么走的路线？",
                  "她离开母亲去求学那年多大？"):
            self.assertFalse(fa.topic_widen(q), q)


@unittest.skipUnless(os.path.exists(STORY), "story file missing")
class FamilyLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.story = fa.story_sentences(STORY)

    def pick(self, q):
        return fa.select_lines(q, self.story)

    def test_at_most_cap(self):
        for q in ("你外婆爱听戏吗？", "你父亲穿什么样的鞋？", "说说你母亲带你做研究的那些年",
                  "小时候家里人都喜欢什么？"):
            self.assertLessEqual(len(self.pick(q)), max(fa.PICK_MAX, fa.PICK_OPEN_MAX), q)

    def test_scene_continues(self):
        # a scene the question names keeps the lines that go on with it
        lines = self.pick("葬礼那天你哭了吗？")
        self.assertTrue(any("葬礼" in l for l in lines))
        self.assertTrue(any("眼泪" in l for l in lines))

    def test_kin_only_no_followon(self):
        # an open question on one relative sends lines naming them, not the
        # next line about her
        for line in self.pick("你外婆爱听戏吗？"):
            self.assertTrue(fa.kin_names(line), line)

    def test_ranked_pick_bar(self):
        own = [5.0, 1.0, None, 4.0]
        rel = [True, True, False, True]
        self.assertEqual(fa._ranked_pick(own, rel, rel, [False] * 4, cap=3, ratio=0.7), [0, 3])
        # topic lines skip the bar
        self.assertEqual(fa._ranked_pick(own, rel, rel, [False] * 4, topic=True, cap=3), [0, 1, 3])

    def test_ranked_pick_scene_chain(self):
        own = [5.0, 0.0, 0.0, 0.0]
        own_rel = [True, False, False, False]
        rel = [True, True, True, False]
        self.assertEqual(fa._ranked_pick(own, own_rel, rel, [True, False, False, False],
                                         topic=True, cap=3), [0, 1, 2])
        self.assertEqual(fa._ranked_pick(own, own_rel, rel, [False] * 4, topic=True, cap=3), [0])


class GapRepeat(unittest.TestCase):
    def test_repeat_dropped(self):
        out, dropped = dc.unsure_tail("q", "我记不清了。没印象。", "")
        self.assertEqual(out, "我记不清了。")
        self.assertEqual(len(dropped), 1)

    def test_question_kept(self):
        text = "那段我记不清了。真的记不清了吗？我想是的。"
        self.assertEqual(dc.unsure_tail("q", text, "")[0], text)

    def test_reply_backed_kept(self):
        text = "我记不清了。确实没印象。是的，那时太小。"
        self.assertEqual(dc.unsure_tail("q", text, "")[0], text)

    def test_gap_only_direct(self):
        self.assertFalse(dc._gap_only("真的记不清了吗？"))
        self.assertFalse(dc._gap_only("确实没印象。", "我想是的。"))
        self.assertTrue(dc._gap_only("确实没印象。", "那时太小。"))


if __name__ == "__main__":
    unittest.main()
