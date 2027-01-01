"""r88 (r87 plan V1-V4): a cut or rewrite must not lose card-backed points,
the gacha line is only for gacha questions, ordinary phrases are not names,
and a lone name with its own 阮·梅 story card is retrievable.  All samples are
written for this file; none come from a sealed question set."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import persona_retrieval as pr  # noqa: E402

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}
CARD_TEXT = ("罗浮的停云遇害后，阮·梅受托，接下了送停云回乡的事。"
             "任务「云上的归途」中，她在第3天抵达。黑塔是天才俱乐部第83号会员。")
CARDS = [{"id": "test:card", "title": "测试卡", "text": CARD_TEXT}]
CARD = agent.norm_text(CARD_TEXT)


def reviewer(flags, rewrite):
    calls = []

    def fake(cfg, payload, timeout=60):
        calls.append(payload)
        if "角色一致性审校员" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake, calls


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        value = func(*args, **kwargs)
    return value, out.getvalue()


class PointGateTests(unittest.TestCase):
    def test_cut_that_drops_grounded_sentence_is_reverted(self):
        before = "是罗浮的人托付的。我接下了送停云回乡的事。那一路我走得很慢。"
        after = "是罗浮的人托付的。那一路我走得很慢。"
        got, log = quiet(agent.keep_knowledge_points, "T4专名绑定", before, after,
                         CARD, "是谁把停云的事托付给你的？")
        self.assertEqual(got, before)
        self.assertIn("[回退] T4专名绑定 丢失:", log)

    def test_lost_title_and_number_revert(self):
        before = "在「云上的归途」里，我第3天才到。"
        got, log = quiet(agent.keep_knowledge_points, "改写", before,
                         "我只是走了很久。", CARD, "你在哪个任务里走过归途？")
        self.assertEqual(got, before)
        self.assertIn("云上的归途", log)

    def test_version_number_is_not_a_point(self):
        after = "在「云上的归途」里。"
        got, log = quiet(agent.keep_knowledge_points, "出戏",
                         "在3.8版本的「云上的归途」里。", after, CARD, "哪个任务")
        self.assertEqual(got, after)
        self.assertEqual(log, "")

    def test_confirmed_fabrication_stays_cut(self):
        after = "我接下了送停云回乡的事。"
        got, _ = quiet(agent.keep_knowledge_points, "T4专名绑定",
                       "黑塔是科学狂人。" + after, after, CARD, "黑塔是什么样的人",
                       exclude_names={"科学狂人"})
        self.assertEqual(got, after)

    def test_paraphrase_keeping_points_is_accepted(self):
        before = "我接下了送停云回乡的事。"
        after = "送停云回乡的事，是我接下的。"
        got, log = quiet(agent.keep_knowledge_points, "改写", before, after,
                         CARD, "停云回乡是谁送的？")
        self.assertEqual(got, after)
        self.assertEqual(log, "")

    def test_no_cards_no_gate(self):
        self.assertEqual(agent.keep_knowledge_points("改写", "甲。", "乙。", "", "问"),
                         "乙。")


class RewriteGateIntegration(unittest.TestCase):
    def test_rewrite_that_inserts_game_talk_and_drops_title_is_rejected(self):
        answer = "在「云上的归途」里，我第3天才到。希望对你有帮助。"
        fake, calls = reviewer({"assistant_tone": True,
                                "proper_nouns": ["云上的归途"],
                                "spans": ["希望对你有帮助。"]},
                               "那是游戏里的说法。我只是走了很久。")
        # The made-up title lives in this file's card, not in the real corpus.
        with patch.object(agent, "model_chat", fake), \
                patch.object(agent, "is_known_proper_name",
                             lambda name, question="": name in CARD_TEXT):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "你在哪个任务里走过归途？", answer, history=[],
                             turn_kind="lore", cards=CARDS)
        self.assertIn("云上的归途", got)
        self.assertIn("第3天", got)
        self.assertNotIn("游戏里的说法", got)
        rewrite_calls = [c for c in calls
                         if "角色一致性审校员" not in c["messages"][0]["content"]]
        for call in rewrite_calls:
            self.assertNotIn("游戏里的说法", call["messages"][0]["content"])

    def test_invented_name_is_still_removed(self):
        answer = "我接下了送停云回乡的事。路上种着火星蕨。"
        fake, _ = reviewer({"proper_nouns": ["火星蕨"]}, "我接下了送停云回乡的事。")
        with patch.object(agent, "model_chat", fake), \
                patch.object(agent, "is_known_proper_name",
                             lambda name, question="": name != "火星蕨"):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "停云回乡是谁送的？", answer, history=[],
                             turn_kind="lore", cards=CARDS)
        self.assertNotIn("火星蕨", got)
        self.assertIn("送停云回乡", got)
        self.assertNotIn("[回退]", log)

    def test_ordinary_phrase_binding_is_not_cut(self):
        answer = "是罗浮的人托付的，我接下了送她回乡的事。"
        fake, _ = reviewer({"noun_bindings": [
            {"name": "送她回乡的事", "bound_to": "罗浮", "quote": ""}]}, answer)
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "是谁把停云的事托付给你的？", answer, history=[],
                             turn_kind="lore", cards=CARDS)
        self.assertIn("送她回乡的事", got)
        self.assertNotIn("[T4专名绑定] 对不上", log)


class GameTalkTests(unittest.TestCase):
    def test_prompt_line_only_for_gacha(self):
        self.assertNotIn("游戏里的", agent.PERSONA_REWRITE_SYSTEM)
        self.assertNotIn("游戏里的", agent.persona_rewrite_system("你在哪个任务里"))
        self.assertIn("游戏里的", agent.persona_rewrite_system("十连保底能抽到你吗"))

    def test_unprompted_game_talk_is_stripped(self):
        got, _ = quiet(agent.strip_unprompted_game_talk,
                       "那是游戏里的说法。我在「云上的归途」里走了三天。", "你走过哪条路")
        self.assertEqual(got, "我在「云上的归途」里走了三天。")

    def test_gacha_question_keeps_denial(self):
        text = "那是游戏里的说法。我不在什么卡池里。"
        got, _ = quiet(agent.strip_unprompted_game_talk, text, "抽卡能抽到你吗")
        self.assertEqual(got, text)

    def test_never_empties_answer(self):
        got, _ = quiet(agent.strip_unprompted_game_talk, "那是游戏里的说法。", "问")
        self.assertEqual(got, "那是游戏里的说法。")


class NameLikenessTests(unittest.TestCase):
    def test_descriptions_are_not_names(self):
        for phrase in ("送她回乡的事", "托付我的人", "这件事", "他留下的话"):
            self.assertFalse(agent.looks_like_proper_name(phrase), phrase)
        for name in ("火星蕨", "云上的归途", "终末视界•飞跃开拓"):
            self.assertTrue(agent.looks_like_proper_name(name), name)

    def test_binding_rules(self):
        q = agent.norm_text("是谁把停云的事托付给你的？")
        phrase = {"name": "送她回乡的事", "bound_to": "", "_answer": "x"}
        self.assertTrue(agent._binding_supported(phrase, CARD, q))
        fake = {"name": "火星蕨", "bound_to": "", "_answer": "x"}
        self.assertFalse(agent._binding_supported(fake, CARD, q))


class LoneNameStoryCardTests(unittest.TestCase):
    CARDS = [{"id": "a", "title": "停云与忘归人", "text": "阮·梅救下停云。"},
             {"id": "b", "title": "翡翠", "text": "翡翠是一种宝石。"}]

    def test_own_card_with_her_event_unlocks(self):
        with patch.object(pr, "_guard_terms", lambda: ["停云", "翡翠"]):
            self.assertTrue(pr._lone_name_story_card(
                "是谁把停云的事托付给你的？", {"停云"}, self.CARDS))
            self.assertFalse(pr._lone_name_story_card(
                "翡翠和和田玉怎么区分", {"翡翠"}, self.CARDS))

    def test_name_without_own_card_stays_blocked(self):
        with patch.object(pr, "_guard_terms", lambda: ["黑天鹅"]):
            self.assertFalse(pr._lone_name_story_card(
                "黑天鹅你见过吗", {"天鹅"}, self.CARDS))


if __name__ == "__main__":
    unittest.main()
