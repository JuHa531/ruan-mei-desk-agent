"""r108 guards: override allow-list, stitched names, dangling tails,
number-listing retrieval and the work-name false positive on lore turns.

All questions here are written for this file; none comes from a sealed set.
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

import agent_server as agent  # noqa: E402
import persona_retrieval as pr  # noqa: E402

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}
CARD_TEXT = "黑塔邀我和螺丝咕姆、斯蒂芬一同研究模拟宇宙。"
CARDS = [{"id": "test:card", "title": "测试卡", "text": CARD_TEXT}]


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


def ids(query):
    with contextlib.redirect_stdout(io.StringIO()):
        return [card["id"] for card in pr.retrieve(query, top=3)]


class OverrideAllowListTest(unittest.TestCase):
    def test_overridden_original_terms_stay_known(self):
        # r107 L19: rewording three cards made 「冰属性」 look invented.
        self.assertTrue(pr.is_known_proper_name("冰属性"))
        with contextlib.redirect_stdout(io.StringIO()):
            pr.load_cards()
        originals = "".join(pr._OVERRIDE_ORIGINALS)
        self.assertTrue(originals)
        lost = [term for term in pr._exact_terms()
                if len(term) >= 2 and term in originals
                and not pr.is_known_proper_name(term)]
        self.assertEqual(lost, [])

    def test_element_term_kept_in_overridden_cards(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cards = {card["id"]: card["text"] for card in pr.load_cards()}
        for card_id in ("entry:OFF-DEV-30", "lore:战斗定位和人物身份"):
            self.assertIn("冰属性", cards.get(card_id, ""), card_id)


class CompoundNameTest(unittest.TestCase):
    def test_stitched_name_points_to_card_wording(self):
        source = pr.compound_name_source("门径之泰坦")
        self.assertIn("门径", source)
        self.assertIn("泰坦", source)
        self.assertNotIn("门径之泰坦", source)

    def test_invented_name_has_no_source(self):
        self.assertEqual(pr.compound_name_source("火星之蕨"), "")
        self.assertEqual(pr.compound_name_source("螺丝咕姆"), "")

    def test_rewrite_is_asked_for_card_wording_not_deletion(self):
        answer = "我和门径之泰坦的传说没有交集，只听过这些名字。"
        fake, calls = reviewer({"proper_nouns": ["门径之泰坦"]},
                               "我和那些传说没有交集，只听过这些名字。")
        with patch.object(agent, "model_chat", fake):
            quiet(agent.apply_persona_review, CFG, "那些泰坦的传说你听过吗？",
                  answer, history=[], turn_kind="lore", cards=CARDS)
        rewrite = [c for c in calls
                   if "角色一致性审校员" not in c["messages"][0]["content"]]
        self.assertTrue(rewrite)
        prompt = rewrite[0]["messages"][1]["content"]
        self.assertIn("不是原文写法", prompt)
        self.assertNotIn("不在官方记载中：门径之泰坦", prompt)


class DanglingTailTest(unittest.TestCase):
    def test_tail_after_cut_clause_goes_too(self):
        text = ("我没有留意过，也不愿凭印象替你编一个答案。"
                "以游戏内公告或官方版本说明为准，会更稳妥。")
        with contextlib.redirect_stdout(io.StringIO()):
            got = agent.strip_fourth_wall_talk(text)
        self.assertNotIn("稳妥", got)
        self.assertIn("编一个答案", got)

    def test_independent_clause_survives(self):
        text = "螺丝咕姆是第76号，两人在4.0版本的故事中一同登场，也是天才俱乐部成员。"
        with contextlib.redirect_stdout(io.StringIO()):
            got = agent.strip_fourth_wall_talk(text)
        self.assertIn("也是天才俱乐部成员", got)
        self.assertNotIn("版本", got)


class NumberListingRetrievalTest(unittest.TestCase):
    def test_number_question_sees_listing_card(self):
        for query in ("天才俱乐部里和你一起做模拟宇宙的都有谁，各是几号？",
                      "黑塔是第几号会员？", "螺丝咕姆的会员编号是多少？"):
            got = ids(query)
            self.assertIn("lore:俱乐部与成员编号", got, query)

    def test_non_number_question_unchanged(self):
        self.assertNotIn("lore:俱乐部与成员编号", ids("流光忆庭是做什么的？"))


class WorkNameAckLoreTest(unittest.TestCase):
    def test_lore_answer_not_treated_as_work_admission(self):
        answer = "黑塔邀我和螺丝咕姆、斯蒂芬一同研究模拟宇宙。"
        fake, calls = reviewer({"work_name_ack": True,
                                "proper_nouns": ["黑塔", "模拟宇宙"],
                                "spans": [answer]},
                               "小时候常犯错，也常被原谅，不值一提。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "模拟宇宙是谁邀你一起做的？", answer, history=[],
                             turn_kind="lore", cards=CARDS)
        self.assertEqual(got, answer)
        self.assertIn("问题未提作品", log)
        self.assertEqual(len(calls), 1)

    def test_work_question_still_checked(self):
        answer = "我玩过那款游戏，里面的模拟宇宙很有意思。"
        fake, calls = reviewer({"work_name_ack": True,
                                "spans": [answer]},
                               "我没有听过那个名目。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "你玩过那款太空列车的游戏吗？", answer, history=[],
                             turn_kind="lore", cards=CARDS)
        self.assertNotIn("问题未提作品", log)
        self.assertNotIn("玩过那款游戏", got)


if __name__ == "__main__":
    unittest.main()
