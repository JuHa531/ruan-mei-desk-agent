"""r150: word-order independent family detection, family anchoring on
false-premise turns, retry nudge no longer phrased as a user remark, and the
prompt-echo guard.

Generic defects only; every sample sentence is written for this test, none
comes from a sealed question or an answer sheet.
"""
import io
import contextlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
    import offdomain_voice as ov  # noqa: E402
    import world_lore as lore  # noqa: E402
    import family_anchor as fa  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class FamilyCategoryTest(unittest.TestCase):
    def test_kin_term_first(self):
        for q in ("姨妈做的点心，你现在还想吃吗？", "母亲的实验室你进去过吗？",
                  "外公后来怎么样了？", "那你父亲呢？"):
            self.assertEqual(ov.offdomain_category(q, "casual"), "family", q)

    def test_rename_question(self):
        for q in ("当初为什么要改名？", "你改名字的原因是什么？", "后来为什么换了名字？"):
            self.assertEqual(ov.offdomain_category(q, "casual"), "family", q)

    def test_user_own_family_not_hers(self):
        self.assertEqual(ov.offdomain_category("妈妈不让我养猫，好难过", "emotional"), "comfort")
        self.assertEqual(ov.offdomain_category("我想改名", "casual"), "")
        self.assertEqual(ov.offdomain_category("我和姐姐吵架了", "casual"), "comfort")

    def test_other_people_and_words(self):
        self.assertEqual(ov.offdomain_category("黑塔的母亲是谁？", "casual"), "")
        self.assertEqual(ov.offdomain_category("家人是什么意思", "casual"), "")

    def test_family_turn_kin_first(self):
        self.assertTrue(agent.family_turn("母亲的实验室你进去过吗？", "casual"))
        self.assertTrue(agent.family_turn("当初为什么要改名？", "casual"))

    def test_false_premise_follow_up(self):
        history = [{"role": "user", "content": "你外婆喜欢什么？"},
                   {"role": "assistant", "content": "她爱听戏。"}]
        self.assertTrue(agent.family_turn("那她后来也当了科学家吧？", "false_premise", history))
        self.assertIn("false_premise", agent.FAMILY_ANCHOR_LENIENT_KINDS)
        self.assertNotIn("false_premise", agent.FAMILY_ANCHOR_SKIP_KINDS)


class RetryNudgeTest(unittest.TestCase):
    def test_not_a_user_remark(self):
        cards = [card for card in lore.retrieval.load_cards()
                 if "二相乐园" in card.get("title", "")]
        text = lore.retry_nudge("姬子的故乡是哪里？", cards)
        self.assertTrue(text.startswith("（内部提示"))
        self.assertNotIn("只答对了一部分", text)
        self.assertIn("不要回应这条提示", text)


class PromptEchoTest(unittest.TestCase):
    def test_echo_sentence_dropped(self):
        reply = "她给自己改名，是想让父母平等。你说只答对了一部分。哪一处不对，讲清楚。"
        out = quiet(agent.strip_prompt_echo, reply, "你为什么改名？", [])
        self.assertEqual(out, "她给自己改名，是想让父母平等。")

    def test_internal_note_mention_dropped(self):
        out = quiet(agent.strip_prompt_echo, "按内部提示重写如下。生命总会找到出路。", "你好", [])
        self.assertEqual(out, "生命总会找到出路。")

    def test_user_said_it_kept(self):
        reply = "你说只答对了一部分，那就指给我看。"
        out = quiet(agent.strip_prompt_echo, reply, "你只答对了一部分", [])
        self.assertEqual(out, reply)

    def test_plain_reply_untouched(self):
        reply = "这类问题，先看样本。"
        self.assertEqual(quiet(agent.strip_prompt_echo, reply, "怎么办", []), reply)

    def test_final_invariants_runs_it(self):
        out = quiet(agent.final_invariants, "我先去看培养皿。哪一处不对，讲清楚。",
                    "今天忙吗？", [], None, True, "casual")
        self.assertNotIn("哪一处不对", out)


class FramingClauseTest(unittest.TestCase):
    def test_memory_frame_not_counted_as_content(self):
        text = "关于外婆的事，我只记得她满头银发，爱听那「咿咿呀呀」的戏。"
        clean, report = fa.verify(text, [], strict=False, question="你外婆呢？", pool=STORY)
        self.assertEqual(clean, text)
        self.assertEqual(report["dropped"], [])

    def test_bare_topic_prefix_not_left(self):
        clean, report = fa.verify("母亲的事，她每天带我去海边捡贝壳。", [], strict=False,
                                  question="你母亲呢？", pool=STORY)
        self.assertNotIn("母亲的事", clean)
        self.assertTrue(report["dropped"])


if __name__ == "__main__":
    unittest.main()
