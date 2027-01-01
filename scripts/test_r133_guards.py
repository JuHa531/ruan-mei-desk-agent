"""r133 guard tests: result-checked real-source removal and fact-based hindsight.

Rules are general (no sealed-question ids).  Sentences come from the r132
tester probes (test-logs/r132_probe*.log) plus new writer variants
(test-logs/r133_probe_extra.py).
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


class SourceResultCheckTest(unittest.TestCase):
    CASES = [
        ("正如PV中展示的那样，我在空间站做研究。", "我在空间站做研究。"),
        ("官方说法是，我出身于嘉阳。", "我出身于嘉阳。"),
        ("游戏里的剧情告诉你，我在空间站。", "我在空间站。"),
        ("如官网所说，我是第81号。", "我是第81号。"),
        ("就像宣传片里那样，我常在实验室。", "我常在实验室。"),
        ("官网写的是我生于嘉阳。", retrieval.NEUTRAL_FALLBACK),  # r135: one clause
        ("在游戏剧情中，我和黑塔是同事。", "我和黑塔是同事。"),
        ("宣传片里展示过的那只猫，是我养的。", retrieval.NEUTRAL_FALLBACK),  # r135
        ("我和黑塔共事，这在主线剧情里也交代过。", "我和黑塔共事。"),
        ("剧情文本说我爱下棋。", retrieval.NEUTRAL_FALLBACK),  # r135
        ("「四末说」是千星纪游记下厄兆先锋流传的一则预言。", retrieval.NEUTRAL_FALLBACK),  # r135
        ("PV里讲过四末说。", retrieval.NEUTRAL_FALLBACK),  # r135: no hearsay rewrite
    ]

    def test_cases(self):
        for text, expected in self.CASES:
            with self.subTest(text=text):
                got = retrieval.strip_record_talk(text)
                self.assertEqual(got, expected)
                self.assertFalse(retrieval.real_source_mentions(got), got)

    def test_in_world_kept(self):
        for text in ("像黑塔说的那样，人偶会说话。", "这出戏的剧情很简单。",
                     "以太战线是一种游戏，游戏里的规则很简单。", "是的，我在。",
                     "那样也好。", "如你所说，点心要趁热。", "过去的事不必再提。",
                     "黑塔的说法未必可信。", "星际和平公司的公告里写着禁运令。"):
            with self.subTest(text=text):
                self.assertEqual(retrieval.strip_record_talk(text), text)

    def test_asked_game_story_kept(self):
        # r135 (planning 2(d)): citing the asked source is still out of world.
        text = "你说的那些剧情我不清楚，我只知道我在空间站。"
        self.assertEqual(retrieval.strip_record_talk(text, "游戏里的剧情怎么写你？"), text)
        self.assertEqual(retrieval.strip_record_talk("游戏里的剧情说我在空间站。",
                                                     "游戏里的剧情怎么写你？"), retrieval.NEUTRAL_FALLBACK)


class HindsightFactTest(unittest.TestCase):
    CARDS = [{"text": "外婆隔着屏幕看着她练习，少女不曾知晓。"}]
    STORY = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直透过屏幕注视着她，日日皆然。"}]

    # r143 P1 (L18 ruling): the knowing lead becomes 「那时我并不知道」, the
    # watched fact stays; a sentence already saying she did not know stays.
    def test_any_wording_removed(self):
        tails = {"后来才明白，外婆一直在看着我。": "外婆一直在看着我，那时我并不知道。",
                 "直到很久以后我才知道，外婆一直看着我。": "外婆一直看着我，那时我并不知道。",
                 "原来外婆一直在屏幕那头看着我。": "外婆一直在屏幕那头看着我，那时我并不知道。",
                 "多年后我才懂得，那道目光从未离开。": "那道目光从未离开，那时我并不知道。",
                 "如今想来，外婆一直看着我。": "外婆一直看着我，那时我并不知道。"}
        for tail, want in tails.items():
            with self.subTest(tail=tail):
                got = agent.strip_unsupported_hindsight("我每天对着屏幕练戏。" + tail, self.CARDS)
                self.assertEqual(got, "我每天对着屏幕练戏。" + want)
        got = agent.strip_unsupported_hindsight("我常对着屏幕练戏。回头再看，她一直在看着我。", self.STORY)
        self.assertEqual(got, "我常对着屏幕练戏。她一直在看着我，那时我并不知道。")
        for tail in ("可我从来不知，外婆每一天都在注视着我。", "外婆的视线，始终在那头。",
                     "那时我还不知道，外婆始终守在屏幕后面。", "我并不晓得，外婆其实一直都在。"):
            with self.subTest(tail=tail):
                text = "我常对着屏幕练戏。" + tail
                self.assertEqual(agent.strip_unsupported_hindsight(text, self.STORY), text)

    def test_kept(self):
        for text in ("我每天对着屏幕练戏，外婆很喜欢听。", "那时我并不知道这些，只是练。",
                     "我练戏。后来我离开了家乡，去了空间站。",
                     "我练戏。现在才明白这个问题的答案并不简单。",
                     "我练戏。我一直看着屏幕练戏。", "我练戏。外婆看着我长大。",
                     "我练戏。我始终在练，没有停。", "我练戏。外婆其实很严厉。"):
            with self.subTest(text=text):
                self.assertEqual(agent.strip_unsupported_hindsight(text, self.STORY), text)

    def test_needs_denying_card(self):
        text = "我练。原来外婆一直在看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, [{"text": "她每天练习。"}]), text)
        self.assertEqual(agent.strip_unsupported_hindsight(text), text)


if __name__ == "__main__":
    unittest.main()
