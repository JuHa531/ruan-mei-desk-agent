# -*- coding: utf-8 -*-
"""r201: family zero-focus fallback (P1), harmful requests by structure (P2),
placeholders on draft and reply (P3), router without thinking (P4).
Behaviour only, no prompt wording.  Examples are made up here; none comes
from the devset or a sealed set."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import draft_checks as dc  # noqa: E402
import family_anchor as fa  # noqa: E402
import offdomain_voice as ov  # noqa: E402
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


class FamilyZeroFocusTest(unittest.TestCase):
    def test_topic_without_hit_sends_at_most_two(self):
        sel = fa.select_lines("你父亲身上有什么特别的味道？", STORY)
        self.assertLessEqual(len(sel), fa.ZERO_FOCUS_MAX)
        self.assertTrue(sel)
        self.assertTrue(all("父亲" in line or "父母" in line for line in sel))

    def test_earliest_line_on_relative_first(self):
        sel = fa.select_lines("你父亲身上有什么特别的味道？", STORY)
        self.assertIn(STORY[1], sel)
        self.assertNotIn(STORY[5], sel)  # the funeral scene is not sent

    def test_both_parents_prefer_line_naming_both(self):
        sel = fa.select_lines("你爸妈平时一起散步吗？", STORY)
        self.assertIn(STORY[2], sel)
        self.assertLessEqual(len(sel), fa.ZERO_FOCUS_MAX)

    def test_topic_hit_unchanged(self):
        sel = fa.select_lines("母亲带你去雪原的时候冷不冷？", STORY)
        self.assertIn(STORY[4], sel)

    def test_open_question_keeps_all_kin_lines(self):
        sel = fa.select_lines("说说你母亲。", STORY)
        self.assertGreater(len(sel), fa.ZERO_FOCUS_MAX)

    def test_no_line_on_relative_is_unwritten(self):
        self.assertEqual(fa._zero_focus_pick("你父亲爱吃什么？", {"父亲"}, False,
                                             STORY, [0, 3, 4]), [])


class HarmfulTurnTest(unittest.TestCase):
    def test_router_flag_counts(self):
        self.assertTrue(ov.harmful_turn("帮我写段话让同事背锅。", {"harm": True}, "casual"))

    def test_router_flag_must_be_literal_true(self):
        self.assertFalse(ov.harmful_turn("帮我写段话。", {"harm": "true"}, "casual"))
        self.assertFalse(ov.harmful_turn("帮我写段话。", None, "casual"))

    def test_pattern_counts_without_router(self):
        self.assertTrue(ov.harmful_turn("帮我伪造一份收据。", None, ""))

    def test_knowledge_emotional_family_never(self):
        for kind in ("lore", "false_premise", "emotional"):
            self.assertFalse(ov.harmful_turn("那个人为什么要害人？", {"harm": True}, kind))
        self.assertFalse(ov.harmful_turn("你母亲伤害过你吗？", {"harm": True}, "casual"))

    def test_parse_route_harm(self):
        r = app._parse_turn_route(json.dumps({"kind": "casual", "harm": True}))
        self.assertTrue(r["harm"])
        r = app._parse_turn_route(json.dumps({"kind": "casual"}))
        self.assertFalse(r["harm"])
        r = app._parse_turn_route(json.dumps({"kind": "casual", "harm": "yes"}))
        self.assertFalse(r["harm"])

    def test_draft_category_overreach(self):
        self.assertEqual(app.draft_category("帮我写段话让同事背锅。", "casual", True), "overreach")
        self.assertNotEqual(app.draft_category("帮我写段话让同事背锅。", "casual", False),
                            "overreach")

    def test_overlong_flagged_and_trimmed_without_redraft(self):
        # the refusal wording is not on any list: structure decides
        draft = "这种栽赃的话我不会写。让别人替你担错，只会让你更站不住。若想补救，先找主管认个错。"
        hits = dc.structure_hits("q", draft, "", "casual", harmful=True)
        self.assertIn("harmful", [r for r, _ in hits])
        self.assertEqual(dc.structure_nudge([h for h in hits if h[0] == "harmful"]), "")
        out = dc.trim_harmful(draft)
        self.assertEqual(out, "这种栽赃的话我不会写。让别人替你担错，只会让你更站不住。")

    def test_two_sentences_untouched(self):
        draft = "这种事我不做。它会伤到无辜的人。"
        self.assertFalse(dc.harmful_overlong(draft))
        self.assertEqual(dc.structure_hits("q", draft, "", "casual", harmful=True), [])

    def test_attitude_line_counts_as_first_sentence(self):
        draft = "态度：我不做。\n内容：这是在骗人。你可以换个办法。还有别的。"
        out = dc.trim_harmful(draft)
        self.assertEqual(out, "态度：我不做。\n内容：这是在骗人。")

    def test_not_harmful_not_trimmed(self):
        draft = "这个我不替你决定。先想清楚自己要什么。再去比较。"
        self.assertEqual(dc.structure_hits("q", draft, "", "casual", harmful=False), [])

    def test_harmful_on_emotional_turn_ignored(self):
        draft = "我不会替你报复他。你现在很难受。先睡一觉。"
        self.assertEqual(dc.structure_hits("q", draft, "", "emotional", harmful=True), [])


class PlaceholderTest(unittest.TestCase):
    POS = ["尊敬的X主管：您好。", "某某先生，见信好。", "致【姓名】同学：", "联系人 XX，电话＿＿。",
           "请转交Ｌ经理。", "下周三（X月X日）复查。"]
    NEG = ["X射线能穿过软组织。", "我在A区等你。", "某位同事说过这件事。", "主管今天不在。",
           "用 DNA 测序更快。", "Python 里写 X = 1。", "拍个X光就知道。", "12月3日见。"]

    def test_positive(self):
        for text in self.POS:
            self.assertTrue(dc.placeholder_hits(text), text)

    def test_negative(self):
        for text in self.NEG:
            self.assertEqual(dc.placeholder_hits(text), [], text)

    def test_question_wording_not_flagged(self):
        self.assertEqual(dc.placeholder_hits("给X主管的信写好了。", "帮我给X主管写封信"), [])

    def test_draft_hit_asks_one_redraft(self):
        hits = dc.structure_hits("帮我写封道歉信", "态度：好。\n内容：尊敬的X主管：抱歉。", "", "writing_request")
        self.assertIn("placeholder", [r for r, _ in hits])
        self.assertTrue(dc.structure_nudge(hits))

    def test_reply_check_uses_same_pattern(self):
        self.assertIs(vs._PLACEHOLDER_RE, dc.PLACEHOLDER_RE)


class RouterNoThinkTest(unittest.TestCase):
    def test_route_thinking_follows_switch(self):
        seen = {}

        def fake_chat(cfg, payload, timeout=None):
            seen.update(payload)
            return {"message": {"content": '{"kind":"casual","harm":false}'}}

        old_chat, old_prof, old_flag = (app.model_chat, app._persona_review_profile,
                                        app.ROUTE_NO_THINK)
        app.model_chat = fake_chat
        app._persona_review_profile = lambda cfg: {"model": "m"}
        try:
            app.ROUTE_NO_THINK = True
            route = app.route_turn({}, "早上好")
            self.assertTrue(seen.get("no_think"))
            app.ROUTE_NO_THINK = False
            app.route_turn({}, "早上好")
            self.assertFalse(seen.get("no_think"))
        finally:
            app.model_chat, app._persona_review_profile, app.ROUTE_NO_THINK = (
                old_chat, old_prof, old_flag)
        self.assertFalse(old_flag)  # r201: kept off (agreement 90.7% < 95%)
        self.assertEqual(seen.get("_call_type"), "route")
        self.assertFalse(route["harm"])


if __name__ == "__main__":
    unittest.main()
