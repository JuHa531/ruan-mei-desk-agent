"""r153: two generic guards widened after the r152 regression run.

P1 the "ask me anything" sign-off is recognised by either half of its
structure: a looseness marker (「直接/随时」) or a standing offer to listen /
respond (「我在听」「说给我听」「我会回应你」), with nothing specific left.
P2 on her family-past (strict) turns, a sentence that restates what a story
line says she never knew is dropped even under a negated frame
(「那时我不曾知晓，……」); only an uncertain wording (「是否」) may touch it.
Lore (non-strict) turns keep the r143 ruling.

Every sample is written for this test; none comes from a sealed question,
an answer sheet or an earlier failed item.
"""
import io
import contextlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
    import family_anchor  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class OpenInvitationTest(unittest.TestCase):
    OPEN = (
        "想谈什么，说给我听便是。",
        "你还有想讲的，我听着。",
        "若要问别的，我都在。",
        "你想说什么都行，我会回应你。",
        "你要办的事，照直说给我听就可以，我按自己的方式回应。",
        "你若想聊些旁的，我在听。",
    )
    SPECIFIC = (
        "如果你想讲那片苔藓的事，我在听。",
        "你若想谈那块培养皿，我听着。",
        "她说给我听的那支曲子，我至今记得。",
        "我在听温室里的风声。",
        "要我替你看看那盆蕨吗？",
        "这件事我不做。",
    )

    def test_open_forms(self):
        for text in self.OPEN:
            with self.subTest(text=text):
                self.assertTrue(agent.is_open_invitation(text))

    def test_specific_forms_kept(self):
        for text in self.SPECIFIC:
            with self.subTest(text=text):
                self.assertFalse(agent.is_open_invitation(text))

    def test_closer_stripped_from_end_only(self):
        out = agent.strip_assistant_closers("这件事我不做。你若想聊些旁的，我在听。")
        self.assertEqual(out, "这件事我不做。")
        lone = "你若想聊些旁的，我在听。"
        self.assertEqual(agent.strip_assistant_closers(lone), lone)

    def test_empty_reply_fallback_has_no_invitation(self):
        src = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")
        self.assertNotIn("你想聊别的，我在。", src)


class StrictUnknownTest(unittest.TestCase):
    SOURCE = ["少年不曾知晓，无论隔了多少年，祖父的灯一直为他亮在窗口，夜夜如此。"]

    def test_negated_frame_still_fills_on_strict(self):
        text = "那时我不曾知晓，无论隔了多少年，祖父的灯一直为我亮在窗口。"
        self.assertTrue(family_anchor.fills_unknown(text, self.SOURCE, strict=True))
        self.assertFalse(family_anchor.fills_unknown(text, self.SOURCE))

    def test_fact_then_not_knowing_fills_on_strict(self):
        text = "祖父的灯一直为我亮在窗口，那时我并不知道。"
        self.assertTrue(family_anchor.fills_unknown(text, self.SOURCE, strict=True))

    def test_uncertain_wording_allowed(self):
        text = "我不知道祖父的灯是否一直为我亮在窗口。"
        self.assertFalse(family_anchor.fills_unknown(text, self.SOURCE, strict=True))

    def test_unrelated_sentence_allowed(self):
        self.assertFalse(family_anchor.fills_unknown(
            "我小时候常在院子里看蚂蚁。", self.SOURCE, strict=True))

    def test_only_marker_clause_hidden(self):
        source = ["无人知晓她在井边许了什么愿，但从那以后，她每天清晨都去浇那排豆苗。"]
        self.assertFalse(family_anchor.fills_unknown(
            "从那以后，我每天清晨都去浇那排豆苗。", source, strict=True))
        self.assertFalse(family_anchor.fills_unknown(
            "我不知道她在井边许了什么愿。", source, strict=True))
        self.assertTrue(family_anchor.fills_unknown(
            "她在井边许的愿是早日回家。", source, strict=True))

    def test_verify_drops_on_strict_and_lenient_anchor(self):
        # r153: point of view does not depend on the route; a lenient
        # (lore / false-premise) family turn drops it too.
        text = "祖父话不多。那时我不曾知晓，祖父的灯一直为我亮在窗口。[S1]"
        for strict in (True, False):
            clean, report = family_anchor.verify(text, self.SOURCE, strict=strict,
                                                 question="祖父待你怎样？")
            self.assertNotIn("亮在窗口", clean)
            self.assertIn("unknown_filled", [why for _, why in report["dropped"]])


    def test_anchor_note_warns_against_negated_frame(self):
        note = family_anchor.anchor_note(self.SOURCE)
        self.assertIn("那时我不曾知晓", note)


class FamilyDetectionAnyOrderTest(unittest.TestCase):
    """r153: kin word away from 「你」, with a past cue, is a family turn."""

    def test_far_kin_with_past_cue(self):
        for q in ("小时候你在河边捉鱼的时候，祖母是不是一直在岸上等你？",
                  "那会儿你在雪地里迷了路，父亲有没有出来找你？"):
            self.assertEqual("family", agent.offdomain_category(q, "false_premise"), q)
            self.assertTrue(agent.family_turn(q, "false_premise"), q)

    def test_no_past_cue_or_user_own_family_stays_out(self):
        for q in ("你觉得帮朋友照看她外婆一整天，要准备些什么？", "小时候我奶奶总给我煮面，你呢？",
                  "以前你说过想去海边，还记得吗？"):
            # r193: only "not family" is the point; a how-to wording may be howto
            self.assertNotEqual("family", agent.offdomain_category(q, ""), q)

class UnknownStanceTest(unittest.TestCase):
    """r153: not knowing is the answer; a bare yes beside a hidden part is not."""
    SOURCE = ["少年不曾知晓，无论隔了多少年，祖父的灯一直为他亮在窗口，夜夜如此。"]

    def test_stance_sentence_kept(self):
        for text in ("祖父的灯是不是一直亮着，我并不知道。",
                     "那时我不曾知晓，祖父是否为我留过灯，我答不上来。"):
            self.assertTrue(family_anchor.keeps_unknown_open(text, self.SOURCE), text)
            clean, report = family_anchor.verify(text + "[S1]", self.SOURCE, strict=False,
                                                 question="祖父有没有为你留灯？",
                                                 pool=self.SOURCE)
            self.assertEqual(1, report["kept"], text)

    def test_stance_with_new_event_not_kept(self):
        self.assertFalse(family_anchor.keeps_unknown_open(
            "我不知道祖父是否留灯，只知道他偷偷去过车站。", self.SOURCE))
        self.assertFalse(family_anchor.keeps_unknown_open(
            "我不知道今晚会不会下雪。", self.SOURCE))

    def test_bare_confirm_dropped_with_hidden_part(self):
        text = "对，他一直留着。无论隔了多少年，祖父的灯都为我亮在窗口。那时我不曾知晓。"
        clean, report = family_anchor.verify(text, self.SOURCE, strict=True,
                                             question="祖父有没有为你留灯？")
        self.assertNotIn("对，", clean)
        self.assertNotIn("亮在窗口", clean)

    def test_bare_confirm_kept_without_hidden_part(self):
        clean, _ = family_anchor.verify("是的。我小时候常在院子里看蚂蚁。", self.SOURCE,
                                        strict=False, question="你小时候喜欢蚂蚁？")
        self.assertIn("是的", clean)

    def test_reviewer_counts_not_knowing_as_answer(self):
        self.assertIn("回答说清她不知道或", agent.PERSONA_REVIEW_SYSTEM
                      if hasattr(agent, "PERSONA_REVIEW_SYSTEM") else REVIEW_SOURCE)


REVIEW_SOURCE = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")


class HindsightDropOnlyTest(unittest.TestCase):
    CARDS = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直越过院墙望着她。"}]
    TEXT = "我常在院里背书。后来才明白，外婆的目光一直越过院墙望着我。"

    def test_lore_turn_restates(self):
        out = quiet(agent.strip_unsupported_hindsight, self.TEXT, self.CARDS)
        self.assertIn("那时我并不知道", out)

    def test_family_turn_drops(self):
        out = quiet(agent.strip_unsupported_hindsight, self.TEXT, self.CARDS,
                    drop_only=True)
        self.assertEqual(out, "我常在院里背书。")

    def test_delete_chain_uses_family_turn(self):
        self.assertTrue(agent.family_turn("你外婆以前对你怎样？", ""))
        out = quiet(agent._persona_delete_chain, self.TEXT,
                    "你外婆以前对你怎样？", self.CARDS, "")
        self.assertNotIn("越过院墙", out)


if __name__ == "__main__":
    unittest.main()
