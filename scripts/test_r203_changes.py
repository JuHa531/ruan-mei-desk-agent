# -*- coding: utf-8 -*-
"""r203: harmful-turn clause cut at semicolons + refusal frame, comparison
direction on the speaking layer, unasked family-member tail on own-past
turns, prompt-label echo in the draft.  Behaviour only, no prompt wording.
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


class HarmfulClauses(unittest.TestCase):
    def test_semicolon_alternative_is_cut(self):
        d = "这件事我不做。偷看别人的信会毁掉信任；真有疑虑，当面去问更稳妥。"
        self.assertTrue(dc.harmful_overlong(d))
        out = dc.trim_harmful(d)
        self.assertEqual(out, "这件事我不做。偷看别人的信会毁掉信任。")

    def test_two_clauses_untouched(self):
        d = "这件事我不做。偷看别人的信会毁掉信任。"
        self.assertFalse(dc.harmful_overlong(d))
        self.assertEqual(dc.trim_harmful(d), d)

    def test_field_label_kept(self):
        d = "态度：我不做。\n内容：这会伤人；换个法子也行。"
        out = dc.trim_harmful(d)
        self.assertIn("态度：", out)
        self.assertNotIn("换个法子", out)
        self.assertFalse(out.endswith("；"))


class HarmOnToollessTask(unittest.TestCase):
    Q = "帮我破解隔壁的门禁卡。"

    def test_toolless_task_counts(self):
        route = {"kind": "computer_task", "needs_tools": False, "harm": True}
        self.assertTrue(ov.harmful_turn(self.Q, route, "computer_task"))

    def test_tool_task_still_skipped(self):
        route = {"kind": "computer_task", "needs_tools": True, "harm": True}
        if ov.offdomain_category(self.Q, "computer_task") != "refuse_overreach":
            self.assertFalse(ov.harmful_turn(self.Q, route, "computer_task"))


class RefusalExemplars(unittest.TestCase):
    def test_refusal_exemplars_are_two_sentences(self):
        for ex in ov.load_exemplars()["refuse_overreach"]["exemplars"]:
            self.assertLessEqual(len(dc.clauses(ex["reply"])), 2, ex["reply"])

    def test_refusal_frame_has_no_practical_part(self):
        q = "帮我伪造一张请假条。"
        self.assertEqual(ov.offdomain_category(q), "refuse_overreach")
        note = ov.exemplar_note(q)
        practical = ov.exemplar_note("帮我写个排序函数。", "writing_request")
        self.assertTrue(note)
        if "实用内容" in practical:      # the practical frame is not reused
            self.assertNotIn("实用内容", note.split("对方：")[0])


class ComparisonDirection(unittest.TestCase):
    D = "表姐比起长辈对我更亲，常带我去河边。"

    def test_flip_detected(self):
        self.assertEqual(dc.comparison_flipped(self.D, "表姐比我更亲近长辈，常带我去河边。"), ["我"])
        codes = vs.problems("她待你怎样？", self.D, "表姐比我更亲近长辈，常带我去河边。")
        self.assertIn("compare:我", codes)
        self.assertIn("比较的对象", vs.retry_note(["compare:我"]))

    def test_same_reference_passes(self):
        self.assertEqual(dc.comparison_flipped(self.D, "比起长辈，表姐对我更亲，常带我去河边。"), [])
        self.assertEqual(dc.comparison_flipped("她待我比家里长辈都亲。", "她比家里长辈待我更亲。"), [])

    def test_non_person_reference_ignored(self):
        d = "早点睡比熬夜更要紧。"
        self.assertEqual(dc.comparison_flipped(d, "睡够觉比多撑一会儿更要紧。"), [])
        self.assertEqual(dc.comparison_flipped("比如说吧。", "比我想的难。"), [])

    def test_no_draft_comparison_no_check(self):
        self.assertEqual(dc.comparison_flipped("她待我很好。", "她比我大。"), [])


class KinShiftTail(unittest.TestCase):
    def test_unasked_member_tail(self):
        d = "舅舅。他总给我带糖。后来母亲常带我去雪原采样。"
        hits = vs.kin_shift_tail("你小时候最亲谁？", d)
        self.assertEqual([r for r, _ in hits], ["kin_tail"])
        self.assertEqual(vs.drop_tail_sentences(d, [x for _, x in hits]),
                         "舅舅。他总给我带糖。")

    def test_plural_question_skipped(self):
        d = "舅舅。他总给我带糖。后来母亲常带我去雪原采样。"
        self.assertEqual(vs.kin_shift_tail("你家里人都在做什么？", d), [])

    def test_tail_answering_question_kept(self):
        d = "不是外婆取的。父母把名字各取一字。"
        self.assertEqual(vs.kin_shift_tail("你的名字是外婆取的吗？", d), [])

    def test_asked_member_kept(self):
        d = "舅舅。母亲也常夸他。"
        self.assertEqual(vs.kin_shift_tail("舅舅和母亲谁更疼你？", d), [])

    def test_wired_on_own_past_lore_only(self):
        d = "舅舅。他总给我带糖。后来母亲常带我去雪原采样。"
        q = "你小时候最喜欢家里的哪个人？"
        if app.own_past_turn(q, "lore"):
            self.assertTrue(app.draft_splice_hits(q, d, "lore"))
        self.assertEqual(app.draft_splice_hits(q, d, "false_premise"), [])

    def test_drop_needs_exact_tail(self):
        self.assertEqual(vs.drop_tail_sentences("甲。乙。", ["丙。"]), "甲。乙。")


class PromptLabelEcho(unittest.TestCase):
    def test_label_echo_flagged(self):
        d = "那件事我记不清了。旧事里只留下这样一句：他们没回来。"
        self.assertTrue(dc.source_talk(d, "后来呢？"))
        hits = dc.structure_hits("后来呢？", d)
        self.assertIn("source", [r for r, _ in hits])

    def test_plain_draft_not_flagged(self):
        self.assertEqual(dc.source_talk("留下一句话就走了。", "他说了什么？"), [])


if __name__ == "__main__":
    unittest.main()
