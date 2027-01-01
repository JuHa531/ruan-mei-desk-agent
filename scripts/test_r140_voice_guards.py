"""r140: lecture-shape check with one follow-up rewrite, player-progress
clauses, story-grounded answers when retrieval is empty, the 阿X nickname
check inside an official name, and the emotional dialogue-denial note.

Every input is written for this file; none comes from a sealed question set
or an earlier failed answer.
"""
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

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
import offdomain_voice as ov  # noqa: E402
import persona_retrieval as pr  # noqa: E402

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}

LECTURE = ("彩虹是太阳光经过空气里的水滴时折射、反射和色散形成的。首先，阳光由多种"
           "颜色的光组成；其次，不同颜色的光折射程度不同，因此被分开。一般来说，"
           "它出现在与太阳相对的方向。")
STANCE = ("那不过是光在水滴里绕了一圈，很普通，却总有人停下来看。阳光进了水滴，"
          "折一次、反一次，各色的光走的路不一样，就被分开了。所以你得背对太阳，"
          "雨后才看得见它。")


class LectureShapeTest(unittest.TestCase):
    def test_connectors_flagged(self):
        self.assertIn("lecture", ov.lecture_defects(LECTURE, "science"))

    def test_entry_opener_flagged_only_for_short_categories(self):
        self.assertIn("no_stance", ov.lecture_defects(LECTURE, "science"))
        self.assertNotIn("no_stance", ov.lecture_defects(LECTURE, ""))

    def test_stance_reply_passes(self):
        self.assertEqual(ov.lecture_defects(STANCE, "science"), [])

    def test_terse_opener_read_with_next_sentence(self):
        text = ("喝，但很少。我偏好茶味压得住奶的那种，糖少，不加小料，喝得出层次。"
                "你若常买，挑配料短的就好，别贪甜，杯子也别太大，够喝就行。")
        self.assertNotIn("no_stance", ov.lecture_defects(text, "modern"))

    def test_family_code_and_short_text_skipped(self):
        self.assertEqual(ov.lecture_defects(LECTURE, "family"), [])
        # r141 P2: code prose outside the block is now checked for connectors.
        self.assertIn("lecture", ov.lecture_defects(LECTURE, "code"))
        self.assertEqual(ov.lecture_defects("首先，其次。", "science"), [])

    def test_exemplars_pass(self):
        for category, block in ov.load_exemplars().items():
            for item in block.get("exemplars") or []:
                self.assertNotIn("lecture", ov.lecture_defects(item["reply"], category),
                                 (category, item["reply"][:20]))

    def test_new_science_triggers(self):
        self.assertEqual(ov.offdomain_category("介绍一下潮汐是怎么来的", "casual"),
                         "science")
        self.assertEqual(ov.offdomain_category("讲讲茶和咖啡有什么区别", "casual"),
                         "science")


def _fake(calls, replies):
    def fake(cfg, payload, timeout=60):
        calls.append(payload)
        if "角色一致性审校员" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
        return {"message": {"content": replies.pop(0)}}
    return fake


class LectureRewriteTest(unittest.TestCase):
    def test_lecture_answer_rewritten(self):
        calls = []
        with patch.object(agent, "model_chat", _fake(calls, [STANCE])), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(CFG, "彩虹为什么会出现？", LECTURE,
                                             turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("讲课式连接词", calls[1]["messages"][-1]["content"])
        self.assertEqual(out, STANCE)

    def test_second_rewrite_when_shape_survives(self):
        calls = []
        with patch.object(agent, "model_chat", _fake(calls, [LECTURE, STANCE])), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(CFG, "彩虹为什么会出现？", LECTURE,
                                             turn_kind="casual")
        self.assertEqual(len(calls), 3)
        self.assertEqual(out, STANCE)

    def test_second_rewrite_failure_keeps_first(self):
        calls = []
        first = LECTURE.replace("彩虹", "虹")

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
            if len(calls) == 2:
                return {"message": {"content": first}}
            raise RuntimeError("network")

        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(CFG, "彩虹为什么会出现？", LECTURE,
                                             turn_kind="casual")
        self.assertEqual(len(calls), 3)
        self.assertNotEqual(out, LECTURE)

    def test_lore_turn_not_judged_on_shape(self):
        calls = []
        with patch.object(agent, "model_chat", _fake(calls, [STANCE])), \
                contextlib.redirect_stdout(io.StringIO()):
            agent.apply_persona_review(CFG, "彩虹为什么会出现？", LECTURE,
                                       turn_kind="lore")
        self.assertEqual(len(calls), 1)


class DialogueDenialTest(unittest.TestCase):
    def test_emotional_denial_gets_note(self):
        calls = []
        reply = "刚才我并没有说过那样的话。"
        with patch.object(agent, "model_chat",
                          _fake(calls, ["你难过，是因为在意。我在这儿，慢慢说。"])), \
                contextlib.redirect_stdout(io.StringIO()):
            agent.apply_persona_review(CFG, "你刚才那句话让我很难过", reply,
                                       turn_kind="emotional",
                                       history=[{"role": "assistant", "content": "嗯。"}])
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("接住对方此刻的情绪", calls[1]["messages"][-1]["content"])

    def test_casual_denial_untouched(self):
        self.assertTrue(agent._DIALOGUE_DENIAL_RE.search("刚才没有留下这样的话"))
        self.assertFalse(agent._DIALOGUE_DENIAL_RE.search("我刚才在看培养皿"))


class GameProgressTest(unittest.TestCase):
    def test_level_and_advice_clauses_dropped(self):
        out = pr.strip_record_talk(
            "那是二相乐园的一段，开拓等级至少二十一，并建议先完成千星城的「月升之前，"
            "与兽共舞」。具体的我不多说。", "「此刻，将群星付之一笑」是哪一段的？")
        self.assertEqual(out, "那是二相乐园的一段。具体的我不多说。")

    def test_quoted_comma_kept(self):
        out = pr.strip_game_progress_talk(
            "「月升之前，与兽共舞」在千星城，参与条件是等级至少二十一。", "那是哪里的事？")
        self.assertEqual(out, "「月升之前，与兽共舞」在千星城。")

    def test_asked_condition_kept(self):
        text = "开拓等级至少21级。"
        self.assertEqual(pr.strip_game_progress_talk(text, "要多少等级才能参与？"), text)

    def test_ordinary_words_untouched(self):
        text = "等级森严的东西我向来不喜欢。"
        self.assertEqual(pr.strip_game_progress_talk(text, "你今天做什么？"), text)

    def test_cards_carry_no_level_gate(self):
        for card in pr.load_cards():
            if card.get("kind") == "corpus":
                continue
            self.assertNotRegex(str(card.get("text") or ""), "开拓等级|建议先完成",
                                card.get("id"))


class StoryGroundedTest(unittest.TestCase):
    QUESTION = "你小时候是谁常带点心来看你？"

    def test_story_name_kept_without_cards(self):
        out, status, _ = pr.guard_answer("阿尔莉丝姨妈。", [], question=self.QUESTION)
        self.assertEqual((out, status), ("阿尔莉丝姨妈。", "story-pass"))

    def test_unrelated_story_name_degraded(self):
        _, status, _ = pr.guard_answer("是黑塔。", [], question=self.QUESTION)
        self.assertEqual(status, "degraded")

    def test_no_official_name_still_degraded(self):
        self.assertIsNone(pr.story_grounded_check("是一位邻居。", self.QUESTION))

    def test_nickname_inside_official_name_not_flagged(self):
        story = [card for card in pr.load_cards()
                 if card.get("kind") == "story_para" and "阿尔莉丝" in card["text"]]
        check = pr.check_answer("阿尔莉丝姨妈。", story, question=self.QUESTION,
                                corpus=False)
        self.assertNotIn("阿尔", check["unknown_terms"])
        check = pr.check_answer("阿尔姨妈。", story, question=self.QUESTION,
                                corpus=False)
        self.assertIn("阿尔", check["unknown_terms"])


if __name__ == "__main__":
    unittest.main()
