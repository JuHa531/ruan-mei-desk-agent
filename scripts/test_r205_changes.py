# -*- coding: utf-8 -*-
"""r205: family zero-hit lines (P1), tail splice after 「记不清」 (P2), empty
main reply (P3), present habits are not her past (P4), voice-stage polarity
and added family facts (P5).  Behaviour only, no prompt wording.  Examples
are made up here; none comes from the devset or a sealed set."""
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

STORY = [
    "在童年时代，母亲就教她认识星图。",
    "外婆满头银发；父亲的手掌很大。",
    "母亲与父亲感情很好，但他们常常拌嘴。",
    "她常常犯错，常被原谅。",
    "再大些时候，母亲带她去雪原采样。",
    "在父母的葬礼上，她穿一身黑衣。",
]
SOURCE = "\n".join(STORY)


class ZeroHitIdentityLineTest(unittest.TestCase):
    def test_one_relative_gets_one_line(self):
        sel = fa.select_lines("你父亲身上有什么特别的味道？", STORY)
        self.assertEqual(list(sel), [STORY[1]])
        self.assertTrue(sel.unmatched)

    def test_scene_lines_not_sent(self):
        sel = fa.select_lines("你母亲做的汤好喝吗？", STORY)
        self.assertEqual(list(sel), [STORY[0]])
        self.assertNotIn(STORY[4], sel)
        self.assertNotIn(STORY[5], sel)

    def test_both_parents_one_line_naming_both(self):
        sel = fa.select_lines("你爸妈平时一起散步吗？", STORY)
        self.assertEqual(list(sel), [STORY[2]])

    def test_topic_hit_not_marked(self):
        sel = fa.select_lines("母亲带你去雪原的时候冷不冷？", STORY)
        self.assertIn(STORY[4], sel)
        self.assertFalse(sel.unmatched)

    def test_plain_note_sends_only_selected_lines(self):
        sel = fa.select_lines("你母亲做的汤好喝吗？", STORY)
        note = fa.plain_anchor_note(sel, STORY)
        self.assertIn(STORY[0], note)
        for line in STORY[1:]:
            self.assertNotIn(line, note)
        self.assertIn(fa.UNMATCHED_NOTE, note)
        self.assertNotIn(fa.UNWRITTEN_NOTE, note)

    def test_plain_note_with_hit_keeps_whole_story(self):
        sel = fa.select_lines("母亲带你去雪原的时候冷不冷？", STORY)
        note = fa.plain_anchor_note(sel, STORY)
        self.assertIn(STORY[5], note)
        self.assertNotIn(fa.UNMATCHED_NOTE, note)


class UnsureTailTest(unittest.TestCase):
    def test_drops_copied_scene(self):
        text = "父亲爱不爱唱歌，我记不清了。只记得外婆满头银发，父亲的手掌很大。"
        out, dropped = dc.unsure_tail("你父亲爱唱歌吗？", text, SOURCE)
        self.assertEqual(out, "父亲爱不爱唱歌，我记不清了。")
        self.assertEqual(len(dropped), 1)

    def test_drops_with_pronoun_swap(self):
        text = "这个我没有印象。再大些时候，母亲带我去雪原采样。"
        out, dropped = dc.unsure_tail("你母亲会做饭吗？", text, SOURCE)
        self.assertEqual(out, "这个我没有印象。")
        self.assertTrue(dropped)

    def test_drops_several(self):
        text = "想不起来了。在父母的葬礼上，我穿一身黑衣。我常常犯错，常被原谅。"
        out, dropped = dc.unsure_tail("你家养过狗吗？", text, SOURCE)
        self.assertEqual(out, "想不起来了。")
        self.assertEqual(len(dropped), 2)

    def test_keeps_sentence_on_the_question(self):
        text = "记不清是哪一年了。再大些时候，母亲带我去雪原采样。"
        out, dropped = dc.unsure_tail("你第一次去雪原采样是几岁？", text, SOURCE)
        self.assertEqual(out, text)
        self.assertEqual(dropped, [])

    def test_keeps_own_words(self):
        text = "我记不清了。如今想来，那时的事大多只剩轮廓。"
        self.assertEqual(dc.unsure_tail("你小时候爱吃什么？", text, SOURCE), (text, []))

    def test_no_gap_no_change(self):
        text = "外婆满头银发，父亲的手掌很大。"
        self.assertEqual(dc.unsure_tail("你外婆长什么样？", text, SOURCE), (text, []))

    def test_keeps_sentence_that_is_itself_unsure(self):
        text = "我记不清了。母亲教我认识星图，但教了多久，我也不记得。"
        self.assertEqual(dc.unsure_tail("你母亲教你下棋吗？", text, SOURCE)[1], [])


class EmptyReplyFallbackTest(unittest.TestCase):
    def test_free_speak_uses_local_model(self):
        calls = []

        def gen(msgs):
            calls.append(msgs)
            return "这类事我向来不急着下结论。你先把情形说完整，我再告诉你我怎么看。"
        text, info = vs.speak_free("你怎么看这件事？", generate=gen, cfg={"model": "x"})
        self.assertEqual(info["used"], "local")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("不打算接", text)

    def test_two_empty_local_replies_give_last_resort(self):
        text, info = vs.speak_free("你怎么看？", generate=lambda m: "",
                                   cfg={"model": "x"})
        self.assertEqual(info["used"], "fixed")
        self.assertEqual(text, vs.FREE_LAST_RESORT)
        self.assertNotIn("不打算接", text)

    def test_placeholder_reply_retried(self):
        replies = iter(["你可以去找X主管谈谈。", "先把账目理清，再谈其他。"])
        text, info = vs.speak_free("同事抢功怎么办？", generate=lambda m: next(replies),
                                   cfg={"model": "x"})
        self.assertEqual(text, "先把账目理清，再谈其他。")
        self.assertEqual(len(info["attempts"]), 2)

    def test_app_fallback_goes_to_local(self):
        with redirect_stdout(io.StringIO()) as buf:
            text = app.empty_reply_fallback(
                {"_voice_stage": {"model": "x"}}, "你今天心情如何？",
                generate=lambda m: "还算平静。实验室里的花开了两朵。")
        self.assertEqual(text, "还算平静。实验室里的花开了两朵。")
        self.assertIn("[空回复兜底]", buf.getvalue())

    def test_fixed_refusal_removed_from_server(self):
        with open(os.path.join(ROOT, "app", "agent_server.py"), encoding="utf-8") as f:
            self.assertNotIn("这个问题我不打算接", f.read())


class PresentHabitTest(unittest.TestCase):
    def test_present_questions(self):
        for q in ("你平时工作间隙喜欢做什么？", "你最近在忙些什么？",
                  "你一般几点睡觉？", "阮·梅现在还喝茶吗？"):
            self.assertTrue(dc.present_habit(q), q)

    def test_past_or_family_or_others_are_not(self):
        for q in ("你小时候平时玩什么？", "你母亲平时喜欢什么？", "她现在在做什么？",
                  "你怎么看现在的年轻人？", "现在想起他们你会难过吗？",
                  "最近天气怎么样？", "你以前每天几点起床？"):
            self.assertFalse(dc.present_habit(q), q)

    def test_present_habit_is_not_own_past(self):
        q = "你平时闲下来的时候最喜欢做什么？"
        self.assertFalse(app.own_past_turn(q, "casual"))
        self.assertNotEqual(app.draft_category(q, "casual"), "past")

    def test_past_question_unchanged(self):
        q = "你小时候最喜欢做什么？"
        self.assertTrue(app.own_past_turn(q, "casual"))
        self.assertEqual(app.draft_category(q, "casual"), "past")


class VoicePolarityAndKinFactTest(unittest.TestCase):
    def test_denial_lost_to_unsure(self):
        q = "你外婆是位画家，常教你画画，对吧？"
        draft = "外婆一辈子爱听戏，从来就不是画家。她教不教我画画，我记不清了。"
        reply = "记不清了。外婆爱听戏。"
        self.assertIn("polarity:denial_lost", vs.problems(q, draft, reply))

    def test_denial_kept_passes(self):
        q = "你外婆是位画家，常教你画画，对吧？"
        draft = "外婆一辈子爱听戏，从来就不是画家。她教不教我画画，我记不清了。"
        reply = "外婆不是画家，她爱听戏。画画的事，我记不清了。"
        self.assertNotIn("polarity:denial_lost", vs.problems(q, draft, reply))

    def test_rhetorical_negation_ignored(self):
        q = "第一次种花要准备什么？"
        draft = "先挑好土，而不是先买花盆。再备一把小铲。"
        reply = "我记不太清你说的品种，先挑好土，再备一把小铲。"
        self.assertNotIn("polarity:denial_lost", vs.problems(q, draft, reply))

    def test_unsure_opening_counts_as_no_denial(self):
        q = "你父亲是厨师吧？"
        draft = "不是，父亲不是厨师。"
        reply = "我没有印象了。父亲的手掌很大。"
        self.assertIn("polarity", vs.problems(q, draft, reply))

    def test_unsure_added(self):
        q = "你喜欢什么花？"
        draft = "我喜欢梅花，冬天开得最好。"
        reply = "记不清了。梅花冬天开得最好。"
        self.assertIn("polarity:unsure_added", vs.problems(q, draft, reply))

    def test_unsure_kept_from_draft_passes(self):
        q = "你父亲爱唱歌吗？"
        draft = "父亲爱不爱唱歌，我记不清了。"
        reply = "这我记不清了，父亲爱不爱唱歌。"
        self.assertNotIn("polarity:unsure_added", vs.problems(q, draft, reply))

    def test_kin_fact_added(self):
        q = "你母亲是做什么的？"
        draft = "母亲是一位科学家，给了我最初的启蒙。"
        for reply in ("母亲是科学家，给了我最初的启蒙。她常在雪原上替我系紧围巾。",
                      "母亲是科学家。母亲每晚给我讲星座的神话故事。",
                      "她是科学家，给我最初的启蒙。父亲总在门口等我们吃晚饭回来。"):
            self.assertTrue(dc.kin_fact_added(q, draft, reply), reply)
            self.assertTrue(any(c.startswith("kin_added:fact")
                                for c in vs.problems(q, draft, reply)), reply)

    def test_kin_paraphrase_passes(self):
        q = "你母亲是做什么的？"
        draft = "母亲是一位科学家，给了我最初的启蒙。"
        for reply in ("母亲是科学家，最初的启蒙就是她给的。",
                      "她是一位科学家。我最初的启蒙，来自母亲。",
                      "科学家。母亲给了我最初的启蒙，我一直记着。"):
            self.assertEqual(dc.kin_fact_added(q, draft, reply), [], reply)


if __name__ == "__main__":
    unittest.main()
