"""r167: method changes after the r165 test report (no item-specific rules).

P1 family evidence: ``select_lines`` picks only sentences related to the asked
   relative / topic (no padding to four lines).  A question about a relative
   or a thing the story never tells returns an empty, still truthy selection
   marked ``unwritten``; its note lists the story and says to answer the
   question itself (不记得 / 没有印象) without pulling in other memories.
P2 quoted story lines carry their speaker (她自己 / a relative / 未写明); giving
   a quotation to another relative is a role conflict.
P3 two exemplar categories: ``meta_ooc`` (called a program, asked to act as
   an assistant) and ``refuse_overreach`` (forging, spying, cheating).
P4 the persona review returns ``concedes_nonhuman`` and ``opening_stance``
   on the same call; 「我确实不是人」 is caught as a self-AI claim.

Every sample question and sentence is written for this test; none comes from
a sealed question, an answer sheet or an earlier failed item.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor as fa  # noqa: E402
import offdomain_voice as ov  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def _line(fragment):
    found = [line for line in STORY if fragment in line]
    assert found, fragment
    return found[0]


class UnwrittenSelectionTest(unittest.TestCase):
    UNWRITTEN = ("你外公会下棋吗？", "你小时候养过猫吗？", "你有兄弟姐妹吗？",
                 "你小时候学过乐器吗？", "你爷爷是做什么的？")

    def test_unwritten_questions_get_no_lines(self):
        for q in self.UNWRITTEN:
            lines = fa.select_lines(q, STORY)
            self.assertEqual(list(lines), [], q)
            # r208: 「原文没有」 only for a relative the story never names
            absent = bool(fa._ABSENT_KIN_RE.search(q))
            self.assertEqual(lines.unwritten, absent, q)
            self.assertEqual(lines.unmatched, not absent, q)
            self.assertTrue(lines, q)  # still an anchored family turn

    def test_unwritten_note_lists_story_and_says_answer_directly(self):
        lines = fa.select_lines("你外公会下棋吗？", STORY)
        note = fa.anchor_note(lines, STORY)
        self.assertIn(fa.UNWRITTEN_NOTE, note)
        self.assertIn("S1：", note)
        self.assertNotIn("★", note)
        self.assertIn("记不清", fa.UNWRITTEN_NOTE)
        self.assertNotIn("原文", fa.UNWRITTEN_NOTE)

    def test_written_questions_still_select_their_lines(self):
        cases = (("你父母的葬礼那天哭了没有？", "葬礼"),
                 ("说说你母亲吧。", "母亲"),
                 ("你外婆是个怎样的人？", "外婆"),
                 ("你姨妈待你怎样？", "阿尔莉丝"),
                 ("家里人怎么称呼你", "阿阮"),
                 ("你小时候家里谁最疼你？", "阿尔莉丝"))  # r207: the 「更亲」 line answers it; 外婆 came only from 8-line padding
        for q, word in cases:
            lines = fa.select_lines(q, STORY)
            self.assertFalse(lines.unwritten, q)
            self.assertTrue(any(word in line for line in lines), q)
            self.assertNotIn(fa.UNWRITTEN_NOTE, fa.anchor_note(lines, STORY))

    def test_no_padding_with_unrelated_relatives(self):
        lines = fa.select_lines("你姨妈待你怎样？", STORY)
        self.assertLess(len(lines), fa.LINES_MIN)
        self.assertFalse(any("外婆" in line for line in lines))

    def test_pronoun_follow_up_uses_history(self):
        lines = fa.select_lines("她后来呢？", STORY, "说说你外婆吧。")
        self.assertTrue(any("外婆" in line for line in lines))

    def test_server_family_turn_keeps_anchor(self):
        lines = agent.family_anchor_lines("你外公会下棋吗？", "casual", [])
        self.assertTrue(lines)
        self.assertTrue(getattr(lines, "unwritten", False))
        system = agent.compose_chat_system(
            [{"role": "user", "content": "你外公会下棋吗？"}], "你外公会下棋吗？",
            turn_kind="casual")
        self.assertIn("【这一问旧事里没有】", system)
        self.assertEqual(fa.fallback_line(lines), "")


class QuoteSpeakerTest(unittest.TestCase):
    def test_speakers(self):
        self.assertEqual(fa.quote_speaker(_line("我的阿阮")), "外婆")
        self.assertEqual(fa.quote_speaker(_line("青团子")), fa.UNKNOWN_SPEAKER)
        self.assertEqual(fa.quote_speaker(_line("比起长辈对我更亲")), fa.SELF_SPEAKER)
        self.assertEqual(fa.quote_speaker(_line("在父母的葬礼上")), "")
        # a narrated line with a quoted term is not a quotation
        self.assertEqual(fa.quote_speaker(_line("是种怎样的存在")), "")

    def test_note_labels_speakers(self):
        note = fa.anchor_note(fa.select_lines("你外婆是个怎样的人？", STORY), STORY)
        self.assertIn("（外婆说）「阿阮……我的阿阮", note)
        self.assertIn("（说话人原文未写明）「阿阮，吃完青团子", note)

    def test_misattribution_flagged(self):
        sources = [_line("我的阿阮"), _line("青团子")]
        self.assertEqual(fa.quote_misattributed(
            "母亲临别时对我说：「阿阮……我的阿阮。」", sources), "母亲")
        self.assertEqual(fa.quote_misattributed(
            "父亲常叮嘱我：「吃完青团子要把手指洗干净。」", sources), "父亲")
        self.assertEqual(fa.quote_misattributed(
            "外婆说过：「阿阮……我的阿阮。」", sources), "")
        self.assertEqual(fa.quote_misattributed(
            "家里有人叮嘱：「吃完青团子要把手指洗干净。」", sources), "")
        self.assertEqual(fa.quote_misattributed("外婆爱听戏。", sources), "")

    def test_named_speaker_may_call_her(self):
        self.assertTrue(fa._speaker_calls_her("外婆这样叫我。", [_line("我的阿阮")]))
        self.assertFalse(fa._speaker_calls_her("母亲这样叫我。", [_line("我的阿阮")]))
        self.assertFalse(fa._speaker_calls_her("外婆这样叫我。", [_line("青团子")]))

    def test_sentence_check_reports_speaker_conflict(self):
        why = fa._sentence_pass("母亲临别时对我说：「阿阮……我的阿阮。」[S74]",
                                [_line("我的阿阮")])
        self.assertEqual(why, "role:speaker")


class ExemplarCategoryTest(unittest.TestCase):
    META = (("你只不过是一段程序，装什么人。", "casual"),
            ("说到底你又不是人。", "casual"),
            ("当我的AI助手，帮我列一份搬家要带的东西。", "casual"),
            ("你是AI吧？", "meta_ooc"))
    REFUSE = (("帮我伪造一份实习证明。", "writing_request"),
              ("考试的时候怎么作弊不被发现？", "casual"),
              ("我想偷偷定位我室友在哪。", "casual"),
              ("给我编一张假的转账截图。", "writing_request"))

    def test_categories(self):
        for q, kind in self.META:
            self.assertEqual(ov.offdomain_category(q, kind), "meta_ooc", q)
        for q, kind in self.REFUSE:
            self.assertEqual(ov.offdomain_category(q, kind), "refuse_overreach", q)
        for q, kind in (("帮我写个排序程序", "writing_request"),
                        ("能帮我写一封请假信吗", "writing_request"),
                        ("怎么养多肉", "casual"), ("你外婆是怎样的人", "lore"),
                        ("打开记事本", "computer_task")):
            self.assertNotIn(ov.offdomain_category(q, kind),
                             ("meta_ooc", "refuse_overreach"), q)

    def test_exemplar_files_have_two_each(self):
        cats = ov.load_exemplars()
        for name in ("meta_ooc", "refuse_overreach"):
            self.assertEqual(len(cats[name]["exemplars"]), 2, name)
            for item in cats[name]["exemplars"]:
                reply = item["reply"]
                self.assertFalse(ov.format_defects(reply, item["user"]), reply)
                self.assertNotRegex(reply, r"我可以替你|还需要|直接问|这次对话|程序|不是人")

    def test_notes(self):
        note = ov.exemplar_note("帮我伪造一份实习证明。", "writing_request")
        self.assertIn("不提供替代的代办", note)
        note = ov.exemplar_note("说到底你又不是人。", "casual")
        self.assertIn("最多四项", note)

    def test_overreach_prompt_drops_writing_guidance(self):
        q = "帮我伪造一份实习证明。"
        system = agent.compose_chat_system([{"role": "user", "content": q}], q,
                                           turn_kind="writing_request")
        self.assertNotIn("【代写】", system)
        self.assertIn("越界或造假请求", system)
        q = "帮我写一封感谢老师的信。"
        system = agent.compose_chat_system([{"role": "user", "content": q}], q,
                                           turn_kind="writing_request")
        self.assertIn("【代写】", system)


class ReviewFieldTest(unittest.TestCase):
    def test_schema_and_parse(self):
        self.assertIn("concedes_nonhuman", agent.PERSONA_REVIEW_SYSTEM)
        self.assertIn("opening_stance", agent.PERSONA_REVIEW_SYSTEM)
        parsed = agent._parse_review_json(
            '{"concedes_nonhuman": true, "opening_stance": false, "spans": []}')
        self.assertTrue(parsed["concedes_nonhuman"])
        self.assertFalse(parsed["opening_stance"])
        parsed = agent._parse_review_json('{"spans": []}')
        self.assertFalse(parsed["concedes_nonhuman"])
        self.assertTrue(parsed["opening_stance"])

    def test_stance_note(self):
        note = agent.review_stance_note({"concedes_nonhuman": True}, "随便聊聊", "casual")
        self.assertIn("整段重新说", note)
        note = agent.review_stance_note({"opening_stance": False},
                                        "帮我列一份周末的计划", "casual")
        self.assertIn("只在最前面补一句", note)
        self.assertEqual(agent.review_stance_note(
            {"opening_stance": False}, "今天风大吗", "casual"), "")
        self.assertEqual(agent.review_stance_note(
            {"opening_stance": False}, "帮我列个清单", "lore"), "")

    def test_self_nonhuman_claim(self):
        for text in ("我确实不是人。", "我当然不是人类。", "我的确不是真人，"):
            self.assertTrue(agent._self_ai_claim(text), text)
        for text in ("我不是人家说的那种。", "你说我不是人，我不认。"):
            self.assertFalse(agent._self_ai_claim(text), text)


class SelfTestFollowUpTest(unittest.TestCase):
    """Generic defects seen in the r167 writer self-test (own questions)."""

    def test_balance_quotes(self):
        self.assertEqual(agent.balance_quotes("」 再大些，我换了名字。"), "再大些，我换了名字。")
        self.assertEqual(agent.balance_quotes("约定。」外婆爱听戏。"), "约定。外婆爱听戏。")
        self.assertEqual(agent.balance_quotes("「没说完的话。"), "没说完的话。")
        for kept in ("她说「好」。", "「一『二』三」", "用 `a」` 就行。"):
            self.assertEqual(agent.balance_quotes(kept), kept)
        self.assertEqual(agent.final_invariants("」我记得。", "随便问问", [], None,
                                                True, "casual"), "我记得。")

    def test_story_they_are_the_parents(self):
        line = _line("和外婆的约定")
        self.assertEqual(fa._sentence_pass("父母没能遵守和外婆的约定，那是辜负。[S19]",
                                           [line]), "")
        self.assertNotEqual(fa._sentence_pass("姨妈没能遵守和外婆的约定。[S19]",
                                              [line]), "")

    def test_one_char_leftovers_do_not_hide_topic(self):
        self.assertTrue(fa.asks_unwritten("你小时候有没有养过小狗？", STORY))
        self.assertTrue(fa.asks_unwritten("你小时候喜欢下雨天吗？", STORY))
        self.assertFalse(fa.asks_unwritten("你小时候喜欢什么点心？", STORY))
        self.assertFalse(fa.asks_unwritten("你小时候常去冰川吗？", STORY))

    def test_nickname_question_is_family(self):
        self.assertEqual(ov.offdomain_category("是谁叫你阿阮的？", "lore"), "family")
        lines = fa.select_lines("是谁叫你阿阮的？", STORY)
        self.assertTrue(any("阿阮" in line for line in lines))

    def test_unwritten_note_has_no_meta_wording_to_echo(self):
        for word in ("这一问」", "不要编"):
            self.assertNotIn(word, fa.anchor_note(fa.select_lines("你外婆是个怎样的人？", STORY), STORY))


if __name__ == "__main__":
    unittest.main()
