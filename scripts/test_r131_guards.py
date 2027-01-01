"""r131 guard tests: clause-level real-source removal and hindsight wording.

Rules are general (no sealed-question ids); probe sentences come from the
r130 tester probe (test-logs/r130_guard_probe.log) and new variants.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (os.path.join(ROOT, "app"), os.path.join(ROOT, "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import agent_server as agent  # noqa: E402
import persona_retrieval as retrieval  # noqa: E402

DANGLING = ("过", "法", "里", "中", "上", "了", "着", "的")


class ClauseSourceRemovalTest(unittest.TestCase):
    def check(self, text, expected, question=""):
        got = retrieval.strip_record_talk(text, question)
        self.assertEqual(got, expected)
        for clause in got.replace("。", "，").split("，"):
            if clause and clause != text:
                self.assertFalse(clause.startswith(DANGLING) and len(clause) < 4, got)

    def test_site_introduced_clause(self):
        self.check("官方网站介绍过，我是天才俱乐部第81号。", "我是天才俱乐部第81号。")

    def test_notice_saying_clause(self):
        self.check("按版本公告的说法，差分宇宙由螺丝咕姆主导。", "差分宇宙由螺丝咕姆主导。")

    def test_official_intro_place(self):
        self.check("在官方介绍中，黑塔是第83号。", "黑塔是第83号。")

    def test_trailer_noun_object_sentence_dropped(self):
        self.check("PV里讲过四末说。那是厄兆先锋流传的预言。", "那是厄兆先锋流传的预言。")

    def test_source_echo_clause_dropped(self):
        self.check("黑塔是第83号，在官方介绍中也这样写。", "黑塔是第83号。")

    def test_middle_clause(self):
        self.check("我喜欢刺绣，按版本公告的说法，差分宇宙由螺丝咕姆主导。",
                   "我喜欢刺绣，差分宇宙由螺丝咕姆主导。")

    def test_said_with_guo_keeps_full_clause(self):
        self.check("官网说过她是第81号。", retrieval.NEUTRAL_FALLBACK)  # r135: one clause, dropped whole

    def test_from_view_of_trailer(self):
        self.check("从千星纪游PV来看，四末说是一则预言。", "四末说是一则预言。")

    def test_official_setting_lead(self):
        self.check("据官方设定，我出身天才俱乐部。", "我出身天才俱乐部。")

    def test_only_source_sentence_not_emptied(self):
        self.assertTrue(retrieval.strip_record_talk("PV里讲过四末说。"))


class ClauseSourceKeepTest(unittest.TestCase):
    def test_in_world_notices_untouched(self):
        for text in ("空间站的公告说今天停电。", "天才俱乐部的介绍里写着她的名字。",
                     "空间站的说明中提到了这件事。", "上次见面，你说过喜欢点心。",
                     "我和黑塔一起喝茶。", "过去的事，就让它过去。",
                     "她在实验室里，中午才出来。", "官方的人来过空间站。"):
            self.assertEqual(retrieval.strip_record_talk(text), text)

    def test_asked_site_kept(self):
        # r135 (planning 2(d)): referring is fine, citing is not.
        text = "你提的官网，我没去看过。"
        self.assertEqual(retrieval.strip_record_talk(text, "官网怎么说？"), text)
        self.assertEqual(retrieval.strip_record_talk("官网说过她是第81号。", "官网怎么说？"),
                         retrieval.NEUTRAL_FALLBACK)

    def test_asked_intro_kept(self):
        text = "在官方介绍中，黑塔是第83号。"
        self.assertEqual(retrieval.strip_record_talk(text, "官方介绍里黑塔是第几号？"), text)

    def test_unasked_source_removed_beside_asked(self):
        got = retrieval.strip_record_talk("我是第81号。PV里讲过四末说。", "官网怎么说？")
        self.assertEqual(got, "我是第81号。")


class HindsightThenUnknowingTest(unittest.TestCase):
    CARDS = [{"text": "外婆隔着屏幕看着她练习，少女不曾知晓。"}]

    # r143 P1 (L18 ruling): 「那时我不曾知晓，她一直看着我」 is the story's
    # own point and stays; only 「后来/如今才明白」 is restated.
    def test_then_unknowing_reveal_kept(self):
        text = "我每天对着屏幕练。只是那时我不曾知晓，她的目光一直透过屏幕落在我身上。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS), text)

    def test_then_unknowing_person_watching_kept(self):
        text = "我每天对着屏幕练。当时我并不知道外婆在看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS), text)

    def test_now_realised_restated(self):
        text = "我每天练。如今才明白她一直在。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS),
                         "我每天练。她一直在，那时我并不知道。")

    def test_bare_admission_kept(self):
        for text in ("我每天对着屏幕练。那时我并不知道。",
                     "我每天练。当时我不知道该怎么办。",
                     "我每天练。那时我不曾知晓这些。"):
            self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS), text)

    def test_kept_without_denying_card(self):
        text = "我练。那时我不曾知晓，她一直看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, [{"text": "她每天练习。"}]), text)
        self.assertEqual(agent.strip_unsupported_hindsight(text), text)

    def test_kept_when_card_tells_it(self):
        cards = [{"text": "那时她并不知道，外婆一直看着她。"}]
        text = "我练了很久。那时我不曾知晓，外婆一直看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, cards), text)


if __name__ == "__main__":
    unittest.main()
