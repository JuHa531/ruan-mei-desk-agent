"""r110: own-story memory only when the turn is about her, bare dialogue reply
fragments, in-character capability/advice wording, first-person self-talk,
release-tag retrieval and the stray-pair dominance exception.

All questions and answers here are written for this file; none comes from a
sealed set.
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


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def ids(cards):
    return [c.get("id") for c in cards]


class OwnStoryMemoryTest(unittest.TestCase):
    def test_world_question_without_her_drops_memory(self):
        route = {"kind": "lore", "about_self": False}
        self.assertTrue(agent.own_story_memory_unwanted(
            route, "模拟宇宙后来的版本换了什么玩法？"))

    def test_question_addressing_her_keeps_memory(self):
        route = {"kind": "lore", "about_self": False}
        self.assertFalse(agent.own_story_memory_unwanted(
            route, "你当初为什么愿意参与模拟宇宙？"))
        self.assertFalse(agent.own_story_memory_unwanted(
            {"kind": "lore", "about_self": True}, "模拟宇宙是谁做的？"))

    def test_non_lore_routes_untouched(self):
        self.assertFalse(agent.own_story_memory_unwanted(
            {"kind": "casual", "about_self": False}, "模拟宇宙好玩吗"))
        self.assertFalse(agent.own_story_memory_unwanted(None, "模拟宇宙"))

    def test_memory_header_forbids_tacked_on_memory(self):
        text = agent.ruanmei_lore_for_prompt("你小时候家里人都做什么？")
        if text:
            self.assertIn("不要另起一段补一件旧事", text)


class BareReplyFragmentTest(unittest.TestCase):
    def test_paragraph_opening_fragment_removed(self):
        text = "我的名字取自两位长辈。\n\n是遗憾。他们走得太早。"
        self.assertEqual(agent.strip_bare_reply_fragment(text),
                         "我的名字取自两位长辈。\n\n他们走得太早。")

    def test_whole_answer_or_first_line_untouched(self):
        self.assertEqual(agent.strip_bare_reply_fragment("是我。"), "是我。")
        self.assertEqual(agent.strip_bare_reply_fragment("是我。\n门开着。"),
                         "是我。\n门开着。")

    def test_longer_sentence_untouched(self):
        text = "先说结论。\n是那间实验室最先出了问题。"
        self.assertEqual(agent.strip_bare_reply_fragment(text), text)

    def test_fragment_only_paragraph_keeps_other_text(self):
        text = "那天下雨。\n是巧合。"
        self.assertEqual(agent.strip_bare_reply_fragment(text), "那天下雨。")

    def test_final_invariants_applies_it(self):
        out = agent.final_invariants("那天很安静。\n\n是告别。人都走了。",
                                     question="那天怎么样？", route_kind="lore")
        self.assertNotIn("是告别。", out)
        self.assertIn("人都走了", out)


class VoiceGuidanceTest(unittest.TestCase):
    def test_casual_guidance_has_no_machine_wording(self):
        text = agent.casual_reply_guidance([], "在吗，今天好闲")
        self.assertTrue(text)
        self.assertNotIn("没有接入相应程序", text)
        self.assertIn("不要说「查不到」", text)
        self.assertIn("职场顾问", text)

    def test_live_info_note(self):
        msg = "帮我看看下周去海边的机票多少钱"
        system = quiet(agent.compose_chat_system,
                       [{"role": "user", "content": msg}], msg, turn_kind="casual")
        self.assertIn("【手边没有的消息】", system)
        msg = "今天中午吃什么好"
        system = quiet(agent.compose_chat_system,
                       [{"role": "user", "content": msg}], msg, turn_kind="casual")
        self.assertNotIn("【手边没有的消息】", system)

    def test_emotional_guidance_forbids_counselling_template(self):
        self.assertIn("你可以尝试以下几点", agent.EMOTIONAL_GUIDANCE)
        self.assertIn("不要编号", agent.EMOTIONAL_GUIDANCE)

    def test_review_flags_capability_and_third_person(self):
        self.assertIn("无法获取实时数据", agent.PERSONA_REVIEW_SYSTEM)
        self.assertIn("第三人称「她」讲阮·梅本人", agent.PERSONA_REVIEW_SYSTEM)

    def test_card_voice_forbids_reply_fragments(self):
        self.assertIn("应答短句", agent.CARD_VOICE_GUIDANCE)

    def test_named_question_gets_first_person_note(self):
        msg = "阮·梅平时是怎样一个人？"
        system = quiet(agent.compose_chat_system,
                       [{"role": "user", "content": msg}], msg, turn_kind="lore")
        self.assertIn("【第一人称】", system)
        other = "黑塔平时是怎样一个人？"
        system = quiet(agent.compose_chat_system,
                       [{"role": "user", "content": other}], other, turn_kind="lore")
        self.assertNotIn("【第一人称】", system)


class ReleaseTagRetrievalTest(unittest.TestCase):
    def test_spaced_version_pulls_tagged_cards(self):
        tags = sorted(pr._known_release_tags())
        self.assertTrue(tags)
        version = tags[-1]
        tagged = [c["id"] for c in pr.load_cards()
                  if "〔%s〕" % version in c["text"]]
        if len(tagged) > 3:
            self.skipTest("too many cards share the newest tag")
        got = ids(quiet(pr.retrieve, "%s 版本那段故事里出了什么事？" % version))
        for card_id in tagged:
            self.assertIn(card_id, got)

    def test_price_is_not_a_version(self):
        self.assertEqual(pr._asked_versions("这杯茶4.7元贵吗"), [])
        self.assertEqual(pr._asked_versions("体重下降了2.5斤"), [])

    def test_unknown_number_ignored(self):
        self.assertEqual(pr._asked_versions("圆周率约等于3.14"), [])


class StrayPairDominanceTest(unittest.TestCase):
    def test_straddling_pair_detected(self):
        value = pr.norm("开拓者身上的东西")
        self.assertTrue(pr._straddles_word(value, "者身"))
        self.assertFalse(pr._straddles_word(value, "开拓"))

    def test_answering_card_not_cut_by_stray_pair(self):
        got = ids(quiet(pr.retrieve, "开拓者身上那颗星核最早从哪来？"))
        texts = " ".join(c["text"] for c in pr.load_cards() if c["id"] in got)
        self.assertIn("植入开拓者", texts.replace("把星核", ""))


if __name__ == "__main__":
    unittest.main()
