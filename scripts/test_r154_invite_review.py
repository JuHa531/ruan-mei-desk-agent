"""r154: the open "ask me anything" sign-off is marked by the persona reviewer
(open_invite_tail + tail_quote) and the code only deletes that quoted sentence
when it really is one of the last two; it never rewrites for it.  The generation
side asks the last sentence to land on something concrete.  The r151-r153
word list stays frozen as the offline fallback.

Every sample is written for this test; none comes from a sealed question,
an answer sheet or an earlier failed item.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import persona_lore  # noqa: E402
from test_r95_guards import CFG, quiet, reviewer  # noqa: E402

ANSWER = ("背阴的石缝留得住水汽，苔藓喜欢那样的地方。"
          "你若把它搬到窗台，三天就会发黄。"
          "往后有什么想不通的，随口来讲便是。")
TAIL = "往后有什么想不通的，随口来讲便是。"


class DropHelperTests(unittest.TestCase):
    def test_last_sentence_hit(self):
        got, removed = agent.drop_reviewed_invite_tail(ANSWER, TAIL)
        self.assertEqual(removed, TAIL)
        self.assertTrue(got.endswith("三天就会发黄。"))

    def test_quote_not_at_end_is_kept(self):
        first = "背阴的石缝留得住水汽，苔藓喜欢那样的地方。"
        got, removed = agent.drop_reviewed_invite_tail(ANSWER, first)
        self.assertEqual(removed, "")
        self.assertEqual(got, ANSWER)

    def test_quote_not_found_is_kept(self):
        got, removed = agent.drop_reviewed_invite_tail(ANSWER, "想聊什么都可以来找我。")
        self.assertEqual(removed, "")
        self.assertEqual(got, ANSWER)

    def test_too_short_after_delete_is_kept(self):
        short = "嗯。想到什么就来说。"
        got, removed = agent.drop_reviewed_invite_tail(short, "想到什么就来说。")
        self.assertEqual(removed, "")
        self.assertEqual(got, short)

    def test_second_last_sentence_hit(self):
        text = ("培养皿换过了。剩下的事你尽管开口。下午三点我去看那批孢子。")
        got, removed = agent.drop_reviewed_invite_tail(text, "剩下的事你尽管开口。")
        self.assertEqual(removed, "剩下的事你尽管开口。")
        self.assertEqual(got, "培养皿换过了。下午三点我去看那批孢子。")

    def test_two_sentence_quote(self):
        text = "种子要先泡一夜，第二天再下土。还有疑问吗？随时来问。"
        got, removed = agent.drop_reviewed_invite_tail(text, "还有疑问吗？随时来问。")
        self.assertEqual(got, "种子要先泡一夜，第二天再下土。")
        self.assertTrue(removed)

    def test_trailing_clause_hit(self):
        text = "我说话一向如此。桌上那盘菌落还等着我看，有空随时来说吧。"
        got, removed = agent.drop_reviewed_invite_tail(text, "有空随时来说吧")
        self.assertEqual(got, "我说话一向如此。桌上那盘菌落还等着我看。")
        self.assertEqual(removed, "有空随时来说吧。")

    def test_leading_clause_not_cut(self):
        text = "我说话一向如此。有空随时来说吧，桌上那盘菌落还等着我看。"
        got, removed = agent.drop_reviewed_invite_tail(text, "有空随时来说吧")
        self.assertEqual(removed, "")
        self.assertEqual(got, text)

    def test_punctuation_noise_tolerated(self):
        got, removed = agent.drop_reviewed_invite_tail(
            ANSWER, "往后有什么想不通的 随口来讲便是")
        self.assertEqual(removed, TAIL)


class ReviewWiringTests(unittest.TestCase):
    def run_review(self, flags, answer=ANSWER, rewrite="改写版。"):
        calls = []
        fake = reviewer(flags, rewrite, calls)
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG, "苔藓为什么长在石缝里？",
                             answer, history=[], turn_kind="casual")
        return got, log, calls

    def test_hit_deletes_without_rewrite(self):
        got, log, calls = self.run_review({
            "assistant_tone": True, "open_invite_tail": True,
            "tail_quote": TAIL, "spans": [TAIL]})
        self.assertNotIn("rewrite", calls)
        self.assertNotIn("随口来讲", got)
        self.assertIn("三天就会发黄", got)
        self.assertIn("[删句] 开放邀约(复核)", log)

    def test_bad_quote_logs_and_keeps(self):
        got, log, _ = self.run_review({
            "open_invite_tail": True, "tail_quote": "完全不在原文里的一句话。"})
        self.assertEqual(got, ANSWER)
        self.assertIn("不删", log)

    def test_concrete_offer_untouched(self):
        text = "这株兰的根有点烂了，得换干一点的土。要我帮你看看这株花吗？"
        got, log, calls = self.run_review({"open_invite_tail": False}, answer=text)
        self.assertEqual(got, text)
        self.assertNotIn("开放邀约", log)
        self.assertNotIn("rewrite", calls)

    def test_other_tone_issue_still_rewrites(self):
        _, _, calls = self.run_review({
            "assistant_tone": True, "open_invite_tail": True, "tail_quote": TAIL,
            "spans": [TAIL, "你若把它搬到窗台，三天就会发黄。"]})
        self.assertIn("rewrite", calls)

    def test_parser_defaults(self):
        parsed = agent._parse_review_json('{"assistant_tone": true}')
        self.assertFalse(parsed["open_invite_tail"])
        self.assertEqual(parsed["tail_quote"], "")


class PromptTests(unittest.TestCase):
    def test_review_prompt_defines_field(self):
        prompt = agent.PERSONA_REVIEW_SYSTEM
        self.assertIn('"open_invite_tail": false', prompt)
        self.assertIn("tail_quote", prompt)
        self.assertIn("要我帮你看看这株花吗", prompt)
        # earlier assistant_tone examples unchanged
        self.assertIn("「感谢你的提问」「随时找我」这类客服礼貌", prompt)

    def test_meta_ooc_positive_close(self):
        self.assertIn("最后一句落在你此刻手边的一件具体事上", agent.META_OOC_GUIDANCE)

    def test_standing_note_in_sync(self):
        self.assertEqual(agent.STANDING_VOICE_NOTE, persona_lore.STANDING_VOICE_NOTE)

    def test_word_list_frozen(self):
        # offline fallback still behaves as in r151-r153
        self.assertTrue(agent.is_open_invitation("你要问什么，直接说就好。"))
        self.assertFalse(agent.is_open_invitation("要我帮你看看这株花吗？"))


if __name__ == "__main__":
    unittest.main()
