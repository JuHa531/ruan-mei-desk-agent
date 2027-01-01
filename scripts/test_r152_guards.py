"""r152: guards judged by sentence structure instead of listed wordings.

P1 open invitation at the end of a reply, P2 present-day aside after a
question about someone else, P3 a first-person frame that tells what the
story says she never knew, P4 a near-verbatim story quote outside the
selected lines in strict family checks.

Every sample is written for this test; none comes from a sealed question,
an answer sheet or an earlier failed item.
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
    import family_anchor  # noqa: E402
    import persona_lore  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class OpenInvitationTest(unittest.TestCase):
    INVITES = [
        "你要问什么，直接说就好。",
        "有事尽管开口。",
        "想聊什么说便是。",
        "还有想问的，随时来问。",
        "若还有别的念头，直接告诉我便是。",
        "你想说的，只管说。",
        "有什么需要，说一声就行。",
        "想问就直接问吧。",
        "别客气，有事随时找我。",
    ]
    KEEP = [
        "要我帮你看看这株花吗？",
        "如果你想问那场实验，我们改天再聊。",
        "你若想看那株兰草，随时来温室。",
        "直接说结论：这株蕨类缺水。",
        "那封信的事，你可以直接问她。",
        "哪一段你没看懂，直接指给我。",
    ]

    def test_open_invitations_detected(self):
        for sentence in self.INVITES:
            self.assertTrue(agent.is_open_invitation(sentence), sentence)

    def test_specific_offers_kept(self):
        for sentence in self.KEEP:
            self.assertFalse(agent.is_open_invitation(sentence), sentence)

    def test_tail_invitation_stripped(self):
        body = "细胞分裂前，染色体先复制一份，再平均分到两个子细胞里。"
        for sentence in self.INVITES[:4]:
            self.assertEqual(quiet(agent.strip_assistant_closers, body + sentence), body)

    def test_specific_tail_kept(self):
        text = "这盆绿萝根已经烂了一半。要我帮你看看这株花吗？"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), text)

    def test_only_sentence_never_emptied(self):
        text = "有事尽管开口。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), text)

    def test_mid_reply_invitation_not_touched(self):
        text = "有事尽管开口。不过今天温室要换土，我会晚些回来。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), text)

    def test_prompt_asks_for_concrete_close(self):
        self.assertIn("开放邀约", agent.STANDING_VOICE_NOTE)
        self.assertEqual(agent.STANDING_VOICE_NOTE, persona_lore.STANDING_VOICE_NOTE)


class PresentAsideTest(unittest.TestCase):
    def test_third_person_question_tail_cut(self):
        text = "父亲平时在工坊里修钟表，话不多。如今实验室里那些蕨类，倒是我每天照看的。"
        out = quiet(agent.strip_present_aside_tail, text, "你父亲平时做什么？")
        self.assertEqual(out, "父亲平时在工坊里修钟表，话不多。")

    def test_question_about_her_now_kept(self):
        text = "在培育一批新的蕨类。如今我每天都去看它们。"
        self.assertEqual(
            quiet(agent.strip_present_aside_tail, text, "你最近在忙什么？"), text)

    def test_tail_linking_back_kept(self):
        text = "父亲平时在工坊里修钟表，话不多。如今我想起他，还是那盏灯。"
        self.assertEqual(
            quiet(agent.strip_present_aside_tail, text, "你父亲平时做什么？"), text)

    def test_tail_without_self_kept(self):
        text = "外婆总坐在窗边织东西，很安静。如今那扇窗早就换掉了。"
        self.assertEqual(
            quiet(agent.strip_present_aside_tail, text, "外婆是什么样的人？"), text)

    def test_past_question_tail_cut(self):
        text = "外婆总坐在窗边织东西，很安静。现在温室里种了很多花，都归我管。"
        out = quiet(agent.strip_present_aside_tail, text, "外婆是什么样的人？")
        self.assertEqual(out, "外婆总坐在窗边织东西，很安静。")


class UnknownFilledTest(unittest.TestCase):
    SOURCE = ["少女不曾知晓，外婆每晚都隔着窗看着她做功课。"]

    def test_remembered_not_knowing_with_hidden_part(self):
        self.assertTrue(family_anchor.fills_unknown(
            "我记得自己不曾知晓，外婆每晚都隔着窗看着我做功课。", self.SOURCE))

    def test_later_realisation(self):
        self.assertTrue(family_anchor.fills_unknown(
            "后来我才明白，外婆每晚都在窗外看着我。", self.SOURCE))

    def test_same_stance_kept(self):
        self.assertFalse(family_anchor.fills_unknown("那时我不曾知晓这些。", self.SOURCE))
        self.assertFalse(family_anchor.fills_unknown(
            "那时我并不知道，外婆每晚隔着窗看着我。", self.SOURCE))

    def test_known_part_of_line_not_hidden(self):
        source = ["无人知晓她在信里写了什么，但此后她更少出门，只守着温室。"]
        self.assertFalse(family_anchor.fills_unknown("如今我也常守着温室。", source))
        self.assertTrue(family_anchor.fills_unknown("如今我知道她在信里写了什么。", source))

    def test_verify_drops_filled_sentence(self):
        text = "外婆话很少。我记得自己不曾知晓，外婆每晚都隔着窗看着我做功课。"
        clean, report = family_anchor.verify(text, self.SOURCE, strict=True,
                                             question="外婆对你怎样？")
        self.assertNotIn("隔着窗", clean)
        self.assertIn("unknown_filled", [why for _, why in report["dropped"]])

    def test_hindsight_guard_same_standard(self):
        cards = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直越过院墙望着她。"}]
        out = quiet(agent.strip_unsupported_hindsight,
                    "我记得自己不曾知晓，外婆的目光一直越过院墙望着我。", cards)
        self.assertNotIn("记得", out)
        self.assertIn("那时我并不知道", out)
        same = "那时我不曾知晓这些。外婆很少说话。"
        self.assertEqual(quiet(agent.strip_unsupported_hindsight, same, cards), same)


class StrictQuoteTest(unittest.TestCase):
    STORY = [
        "少女小时候，父亲常在院子里修那架旧钟。",
        "母亲在灯下教她辨认叶脉的走向。",
        "外婆每年春天都在窗台上种一排薄荷。",
        "少女第一次独自完成实验，是在十岁那年。",
        "后来少女离开了家乡，去了更远的学院。",
    ]

    def test_quote_outside_selection_kept(self):
        lines = self.STORY[:2]
        text = "外婆每年春天都在窗台上种一排薄荷。"
        clean, report = family_anchor.verify(text, lines, strict=True,
                                             question="说说你小时候", quotes=self.STORY)
        self.assertEqual(clean, text)
        self.assertEqual(report["dropped"], [])

    def test_without_quotes_still_dropped(self):
        lines = self.STORY[:2]
        text = "外婆每年春天都在窗台上种一排薄荷。"
        clean, _ = family_anchor.verify(text, lines, strict=True, question="说说你小时候")
        self.assertEqual(clean, "")

    def test_added_event_still_dropped(self):
        lines = self.STORY[:2]
        text = "外婆每年春天都在窗台上种一排薄荷，还抱着我哭了很久。"
        clean, _ = family_anchor.verify(text, lines, strict=True,
                                        question="说说你小时候", quotes=self.STORY)
        self.assertNotIn("哭", clean)

    def test_paraphrase_extrapolation_dropped(self):
        lines = self.STORY[:2]
        text = "外婆后来把整座院子都种满了薄荷，说那是留给我的。"
        clean, _ = family_anchor.verify(text, lines, strict=True,
                                        question="说说你小时候", quotes=self.STORY)
        self.assertNotIn("种满", clean)


if __name__ == "__main__":
    unittest.main()
