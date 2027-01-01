"""r129: regressions from the r128 review (tail-fragment over-deletion,
real-source attribution gaps)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for path in (HERE, os.path.join(ROOT, "app")):
    if path not in sys.path:
        sys.path.insert(0, path)

import agent_server as agent  # noqa: E402
import persona_retrieval as retrieval  # noqa: E402


class TailFragmentKeepTest(unittest.TestCase):
    def test_legitimate_short_answers_kept(self):
        cards = [{"text": "是阮梅。两个人。是母亲。"}]
        cases = [
            ("你要找的人在里面。是阮梅。", ""),
            ("和朋友。两个人。", "她身边还有谁？"),
            ("这是母亲做的。是母亲。", ""),
        ]
        for text, question in cases:
            self.assertEqual(agent.strip_bare_reply_fragment(text, question), text)
            self.assertEqual(
                agent.strip_bare_reply_fragment(text, question, cards), text)

    def test_without_cards_nothing_removed(self):
        text = "我没有守住约定。是辜负。"
        self.assertEqual(agent.strip_bare_reply_fragment(text), text)

    def test_question_word_keeps_fragment(self):
        cards = [{"text": "「是辜负。」"}]
        text = "我没有守住约定。是辜负。"
        self.assertEqual(agent.strip_bare_reply_fragment(text, "那是什么？", cards), text)

    def test_fragment_not_line_in_card_kept(self):
        cards = [{"text": "这件事里藏着辜负的意味"}]
        text = "我没有守住约定。是辜负。"
        self.assertEqual(agent.strip_bare_reply_fragment(text, "", cards), text)


class RealSourceAttributionTest(unittest.TestCase):
    def test_official_site_said(self):
        # r135: a one-clause source sentence is dropped whole (fixed line).
        self.assertEqual(retrieval.strip_record_talk("官网说她是第81号。"), retrieval.NEUTRAL_FALLBACK)

    def test_version_notice_lead(self):
        self.assertEqual(retrieval.strip_record_talk("据1.6版本公告，厄兆先锋流传四末说。"),
                         "厄兆先锋流传四末说。")

    def test_no_dangling_place_word(self):
        out = retrieval.strip_record_talk("是千星纪游PV说明里厄兆先锋流传的预言。")
        # r135: a one-clause source sentence is dropped whole (fixed line).
        self.assertEqual(out, retrieval.NEUTRAL_FALLBACK)

    def test_according_to_site(self):
        self.assertEqual(retrieval.strip_record_talk("根据官网，她出身天才俱乐部。"),
                         "她出身天才俱乐部。")

    def test_in_world_notice_untouched(self):
        for text in ("天才俱乐部发布过公告。", "黑塔空间站贴出公告，说要整修。",
                     "我说过，生命自有其答案。"):
            self.assertEqual(retrieval.strip_record_talk(text), text)

    def test_in_world_notice_kept_beside_real_one(self):
        out = agent.strip_real_source_talk("天才俱乐部公告说她是第81号。据1.6版本公告，她在空间站。")
        self.assertEqual(out, "天才俱乐部公告说她是第81号。她在空间站。")

    def test_user_asked_about_site_kept(self):
        # r135 (planning 2(d)): asked or not, 「官网说X」 is her citing it.
        text = "你说的官网我没看过。我是第81号。"
        self.assertEqual(retrieval.strip_record_talk(text, "官网上怎么介绍你？"), text)
        self.assertEqual(retrieval.strip_record_talk("官网说她是第81号。", "官网上怎么介绍你？"),
                         retrieval.NEUTRAL_FALLBACK)


class HindsightTest(unittest.TestCase):
    CARDS = [{"text": "外婆隔着屏幕看着她练习，少女不曾知晓。"}]

    def test_denied_hindsight_removed(self):
        text = "我那时每天对着屏幕练。有件事我后来才明白，她的目光一直透过屏幕落在我身上。"
        # r143 P1 (L18 ruling): the watched fact is true; only the knowing goes.
        self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS),
                         "我那时每天对着屏幕练。她的目光一直透过屏幕落在我身上，那时我并不知道。")

    def test_kept_without_denial_or_cards(self):
        text = "我那时每天练。后来才明白那是她的心意。"
        self.assertEqual(agent.strip_unsupported_hindsight(text), text)
        self.assertEqual(agent.strip_unsupported_hindsight(
            text, [{"text": "她每天练习。"}]), text)

    def test_kept_when_card_tells_it(self):
        cards = [{"text": "她起初不曾知晓，后来才明白外婆一直看着。"}]
        text = "我练了很久。后来才明白外婆一直看着。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, cards), text)

    def test_only_sentence_kept(self):
        # r135: an emptied reply is the fixed line, never the original.
        text = "后来才明白，她一直在看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, self.CARDS),
                         "她一直在看着我，那时我并不知道。")


class HowtoVoiceTest(unittest.TestCase):
    def test_disclaimers_removed(self):
        self.assertEqual(agent.strip_howto_disclaimer(
            "打开设置里的安全选项就能录入。各品牌名称略有差异。你试试。"),
            "打开设置里的安全选项就能录入。你试试。")
        self.assertEqual(agent.strip_howto_disclaimer(
            "入口在设置里（不同机型位置可能不同），录两次就好。"),
            "入口在设置里，录两次就好。")

    def test_plain_sentences_kept(self):
        for text in ("品牌不同不要紧，我们照常做。",
                     "不同版本的实验条件不一样，所以结果有差异。"):
            self.assertEqual(agent.strip_howto_disclaimer(text), text)

    def test_howto_detection(self):
        self.assertTrue(agent._HOWTO_RE.search("手机怎么设置锁屏密码"))
        self.assertFalse(agent._HOWTO_RE.search("你今天怎么样"))

    def test_note_injected_for_howto_only(self):
        self.assertIn("日常操作求助", agent.HOWTO_VOICE_NOTE)


if __name__ == "__main__":
    unittest.main()
