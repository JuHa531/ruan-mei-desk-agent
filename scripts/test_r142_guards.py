"""r142: 「主人」 is replaced only where it addresses the user, and a turn the
router judges to be about her gets her story cards even without own-past
wording.

Every input is written for this file; none comes from a sealed question set
or an earlier failed answer.
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
import persona_retrieval as pr  # noqa: E402


def _compose(question, kind, about_self=False):
    cards = []
    with contextlib.redirect_stdout(io.StringIO()):
        agent.compose_chat_system([{"role": "user", "content": question}], question,
                                  lore_cards=cards, turn_kind=kind,
                                  about_self=about_self)
    return cards


class VocativeMasterTest(unittest.TestCase):
    NOUN_USES = ["这座庄园的主人很少露面。", "故事的主人公后来离开了。",
                 "她才是这间实验室的主人，你别急。", "这是主人家的院子。",
                 "猫总觉得自己是屋子的主人。", "船的主人把钥匙交给了他。"]
    VOCATIVES = [("我在呢，主人。", "我在呢，亲爱的。"),
                 ("亲爱的主人，晚安。", "亲爱的，晚安。"),
                 ("先去睡吧，主人！", "先去睡吧，亲爱的！"),
                 ("茶凉了，主人大人。", "茶凉了，亲爱的。"),
                 ("你看，主人，花开了。", "你看，亲爱的，花开了。")]

    def test_noun_uses_kept(self):
        for text in self.NOUN_USES:
            self.assertEqual(pr.replace_vocative_master(text), text)
            self.assertEqual(pr.sanitize_persona_voice(text, "这地方归谁？"), text)

    def test_vocatives_replaced(self):
        for text, expected in self.VOCATIVES:
            self.assertEqual(pr.replace_vocative_master(text), expected)
            self.assertNotIn("主人", pr.sanitize_persona_voice(text, "在吗"))

    def test_accepting_master_still_dropped(self):
        for text in ("好的，主人。", "是，主人。", "遵命，主人。"):
            out = pr.sanitize_persona_voice(text, "以后叫我主人")
            self.assertNotIn("主人", out)
            self.assertNotIn("好的", out)


SELF_NO_CUE = ["你对生命为什么这么着迷？", "你平常最爱做的点心是什么？"]
CHAT_ABOUT_HER = ["你今天心情怎么样？", "你喜欢下雨天吗？", "你吃饭了吗？",
                  "你会弹琴吗？", "晚安，你也早点休息。"]


class SelfRouteStoryTest(unittest.TestCase):
    def test_wording_without_past_cue(self):
        for question in SELF_NO_CUE:
            self.assertFalse(pr.asks_about_own_past(question), question)

    def test_about_self_gets_story_on_chat_and_lore_routes(self):
        for kind in ("casual", "emotional", "lore", "false_premise"):
            for question in SELF_NO_CUE:
                cards = _compose(question, kind, about_self=True)
                self.assertTrue(any(c.get("kind") == "story_para" for c in cards),
                                (kind, question))

    def test_about_self_chat_without_story_match_stays_empty(self):
        for kind in ("casual", "emotional"):
            for question in CHAT_ABOUT_HER:
                self.assertEqual(_compose(question, kind, about_self=True), [],
                                 (kind, question))

    def test_meta_route_not_given_story(self):
        for question in SELF_NO_CUE:
            cards = _compose(question, "meta_ooc", about_self=True)
            self.assertFalse(any(c.get("kind") == "story_para" for c in cards),
                             question)

    def test_require_cue_flag(self):
        question = SELF_NO_CUE[0]
        self.assertEqual(pr.retrieve_own_story(question), [])
        self.assertTrue(pr.retrieve_own_story(question, require_cue=False))


if __name__ == "__main__":
    unittest.main()
