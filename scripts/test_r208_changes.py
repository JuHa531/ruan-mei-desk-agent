"""r208: 「原文没有」 only for a relative the story never names; otherwise the
closest lines by meaning are offered as candidates and nothing true is deleted."""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "scripts")]
import numpy as np  # noqa: E402
import agent_server as app  # noqa: E402
import draft_checks as dc  # noqa: E402
import family_anchor as fa  # noqa: E402
import story_semantic as ss  # noqa: E402

STORY = [
    "在童年时代，母亲就教她认识星图。",
    "外婆满头银发；父亲的手掌很大。",
    "母亲与父亲感情很好，但他们常常拌嘴。",
    "再大些时候，母亲带她去雪原采样。",
    "在父母的葬礼上，她穿一身黑衣。",
    "她没有哭出声来。",
]
SOURCE = "\n".join(STORY)
QUARREL = "你爸妈会吵架吗？"


def ranker(*picks):
    return lambda question, story: list(picks)


class SelectionTest(unittest.TestCase):
    def test_absent_relative_is_certain(self):
        sel = fa.select_lines("你爷爷是做什么的？", STORY, semantic=ranker(0))
        self.assertTrue(sel.unwritten)
        self.assertFalse(sel.unmatched)
        self.assertEqual(list(sel), [])

    def test_no_word_match_is_not_called_unwritten(self):
        for q in (QUARREL, "你小时候养过猫吗？", "小时候谁常陪你？"):
            sel = fa.select_lines(q, STORY)
            self.assertFalse(sel.unwritten, q)
            self.assertTrue(sel.unmatched, q)
            for note in (fa.plain_anchor_note(sel, STORY), fa.anchor_note(sel, STORY)):
                self.assertIn(fa.UNMATCHED_NOTE, note)
                self.assertNotIn(fa.UNWRITTEN_NOTE, note)

    def test_meaning_rank_used_only_without_word_match(self):
        self.assertEqual(list(fa.select_lines(QUARREL, STORY, semantic=ranker(5, 2))),
                         [STORY[2], STORY[5]])
        sel = fa.select_lines("母亲带你去雪原冷不冷？", STORY, semantic=ranker(5))
        self.assertNotIn(STORY[5], sel)
        self.assertFalse(sel.unmatched)

    def test_empty_rank_keeps_word_choice(self):
        self.assertEqual(list(fa.select_lines(QUARREL, STORY, semantic=ranker())),
                         list(fa.select_lines(QUARREL, STORY)))

    def test_candidates_are_not_retold_as_last_resort(self):
        self.assertEqual(fa.fallback_line(fa.select_lines(QUARREL, STORY)), "")


class RankTest(unittest.TestCase):
    class Fake:
        def __init__(self):
            self.calls = 0

        def _encode(self, texts):
            self.calls += 1
            return np.eye(len(texts), dtype="float32")

        def query_vector(self, text):
            return np.array([0.1, 0.9, 0.5], dtype="float32")

    def test_order_skips_questions_and_caches(self):
        fake, story = self.Fake(), ["甲。", "乙是什么？", "丙。", "丁。"]
        self.assertEqual(ss.rank("问", story, 2, fake), [2, 3])
        ss.rank("再问", story, 2, fake)
        self.assertEqual(fake.calls, 1)

    def test_failure_returns_nothing(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ss.rank("问", ["戊。"], 2, object()), [])


class GapTailTest(unittest.TestCase):
    GAP = "细节我记不清了。"
    COPY = "在父母的葬礼上，我穿一身黑衣。"

    def setUp(self):
        self.old, app._SPLICE_SOURCE = app._SPLICE_SOURCE, SOURCE
        self.sel = fa.select_lines(QUARREL, STORY)

    def tearDown(self):
        app._SPLICE_SOURCE = self.old

    def test_draft_is_sent_back(self):
        text = self.GAP + self.COPY
        hits = app.draft_structure_hits(QUARREL, text, "casual", [], self.sel)
        self.assertIn("gap_tail", [r for r, _ in hits])
        self.assertIn(self.COPY, dc.structure_nudge(hits))

    def test_consistent_drafts_pass(self):
        for text in (self.GAP, self.COPY):
            hits = app.draft_structure_hits(QUARREL, text, "casual", [], self.sel)
            self.assertNotIn("gap_tail", [r for r, _ in hits])

    def test_unanchored_own_past_turn_is_sent_back(self):
        q, text = "小时候谁常陪你？", self.GAP + "母亲就教我认识星图，在童年时代。"
        hits = app.draft_structure_hits(q, text, "lore", [], [])
        self.assertIn("gap_tail", [r for r, _ in hits])


if __name__ == "__main__":
    unittest.main()
