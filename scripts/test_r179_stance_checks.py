"""r179：首句态度被删只剩定义/正文时 stance_lost 必须命中；问题里已有的专名不判丢失；草稿提示的情绪/往事/拼接三条。
例句均为编写自拟，不取自任何封存卷。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import voice_stage as vs  # noqa: E402


class StanceDroppedTest(unittest.TestCase):
    def test_interest_dropped_to_definition(self):
        d = "我对极光这种现象挺感兴趣。它是太阳风里的带电粒子撞上高层大气后发出的光。"
        r = "是带电粒子发光。太阳风里的粒子撞上高层大气，就亮起来了。"
        self.assertTrue(vs.stance_lost(d, r))

    def test_view_dropped_to_naming(self):
        d = "我觉得月相是看天体运动最直观的例子。月亮绕地球转，被照亮的那一面朝向我们的部分在变。"
        r = "这叫月相。月亮绕地球转，我们看到的亮面一直在变。"
        self.assertTrue(vs.stance_lost(d, r))

    def test_advice_view_dropped_to_steps(self):
        d = "我觉得写简历前先想清楚自己要什么。列出做过的三件实事，每件写结果。"
        r = "列出做过的三件实事。每件写清结果和数字。"
        self.assertTrue(vs.stance_lost(d, r))

    def test_judgment_kept_without_wrapper(self):
        d = "我觉得养多肉最难的是克制。浇水宁少勿多。"
        r = "养多肉最难的是克制。水宁少勿多。"
        self.assertFalse(vs.stance_lost(d, r))

    def test_first_person_stance_kept(self):
        d = "我对极光这种现象挺感兴趣。它是带电粒子撞上高层大气发的光。"
        r = "极光我一向感兴趣。那是带电粒子撞上高层大气时发出的光。"
        self.assertFalse(vs.stance_lost(d, r))

    def test_habit_counts_as_stance(self):
        d = "我更习惯一个人待着。应酬只会消耗我。"
        r = "都不算。我更习惯独处，应酬只会消耗我。"
        self.assertFalse(vs.stance_lost(d, r))

    def test_problems_code(self):
        d = "我对极光这种现象挺感兴趣。它是带电粒子撞上高层大气发的光。"
        self.assertIn("stance_lost", vs.problems("极光是怎么来的", d, "是带电粒子发光。撞上高层大气就亮了。"))


class NounInQuestionTest(unittest.TestCase):
    KNOWN = ("黑塔", "螺丝咕姆")

    def test_name_from_question_not_lost(self):
        codes = vs.problems("黑塔最近在忙什么？", "黑塔在空间站里做她的研究。",
                            "她在空间站里埋头做研究。", known=self.KNOWN)
        self.assertFalse([c for c in codes if c.startswith("noun_lost")])

    def test_name_not_in_question_still_lost(self):
        codes = vs.problems("空间站的主人是谁？", "空间站的主人是黑塔。",
                            "空间站的主人是一位天才。", known=self.KNOWN)
        self.assertIn("noun_lost:黑塔", codes)


class DraftPromptTest(unittest.TestCase):
    def test_emotion_no_i_understand_opener(self):
        self.assertIn("不用「我能理解」", vs.DRAFT_PROMPT)
        self.assertIn("不写成安慰清单或心理疏导步骤", vs.DRAFT_PROMPT)

    def test_narrator_view_kept(self):
        # r182 W2: the narrator-view clause was withdrawn (self as 「少女/她」);
        # past events are told with 「我」 now.
        self.assertNotIn("照旁白视角转述", vs.DRAFT_PROMPT)
        self.assertIn("一律改用「我」来说", vs.DRAFT_PROMPT)
        self.assertIn("不拼接别的原句", vs.DRAFT_PROMPT)

    def test_no_unasked_identity(self):
        self.assertIn("不插入对方没问的身份、编号或经历句", vs.DRAFT_PROMPT)


if __name__ == "__main__":
    unittest.main()
