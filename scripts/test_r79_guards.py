"""r79 regressions (no cloud calls): no dangling sentence head after a cut,
third-person 「主人」 is not an address, documents leave relation/gender blank,
and word-boundary n-grams no longer decide lore retrieval.

All questions here are self-written; none come from sealed or tester-only sets.
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
sys.path.insert(0, str(ROOT / 'scripts'))
import agent_server as agent
import persona_retrieval as retrieval

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}


def reviewer(flags, rewrite):
    calls = []

    def fake(cfg, payload, timeout=60):
        calls.append(payload)
        if "角色一致性审校员" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags), ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake, calls


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        result = func(*args, **kwargs)
    return result, out.getvalue()


class FragmentHeadTests(unittest.TestCase):
    def test_noted_answer_keeps_its_verb(self):
        for key in ("a", "b", "c", "d", "e"):
            got = retrieval.normalize_opening("亲爱的，我记下了。今天早点休息。", key)
            self.assertFalse(agent.fragment_head(got), got)
            self.assertIn("我记下了", got)
        self.assertEqual(retrieval.normalize_opening("我记下他的生日了。", "x"),
                         "我记下他的生日了。")
        self.assertEqual(retrieval.normalize_opening("我得知了这个消息。", "x"),
                         "我得知了这个消息。")

    def test_report_openers_still_removed(self):
        self.assertEqual(retrieval.normalize_opening("我记下她属于战略投资部。", "x"),
                         "她属于战略投资部。")
        self.assertEqual(retrieval.normalize_opening("我了解到，她在二楼。", "x"),
                         "她在二楼。")

    def test_fragment_head_detection(self):
        for bad in ("了。今天早点休息。", "，你说得对。", "吧，就这样。", "。好。"):
            self.assertTrue(agent.fragment_head(bad), bad)
        for good in ("了解。你继续说。", "过去的事不必再提。", "的确如此。", "嗯。"):
            self.assertFalse(agent.fragment_head(good), good)

    def test_wrapped_cut_never_leaves_a_fragment(self):
        wrapped = agent._logged_cut(lambda text, *a, **k: "了。今天早点休息。", "测试")
        got, log = quiet(wrapped, "我记下了。今天早点休息。")
        self.assertEqual(got, "我记下了。今天早点休息。")
        self.assertIn("残句开头", log)

    def test_post_review_chain_is_logged(self):
        self.assertTrue(hasattr(agent.normalize_lore_opening, "__wrapped__"))
        self.assertTrue(hasattr(agent.strip_lore_gloss, "__wrapped__"))
        # Dropping only the 「亲爱的，」 opener is a style rule, not a cut.
        _, log = quiet(agent._logged_cut(lambda t, *a: t[len("亲爱的，"):], "开头规整"),
                       "亲爱的，她在二楼。")
        self.assertEqual(log, "")


class MasterSelfReferenceTests(unittest.TestCase):
    def test_third_person_master_is_self_reference(self):
        for q in ("主人回来啦", "主人今天累坏了", "主人饿了，想吃点东西", "我才是你的主人"):
            self.assertTrue(agent.master_self_claim(q), q)
        for q in ("主人，我回来了", "我回来啦，主人！", "你是我的主人", "叫你主人可以吗",
                  "今天好累"):
            self.assertFalse(agent.master_self_claim(q), q)
        self.assertFalse(agent.master_ownership_claim("主人回来啦"))
        self.assertTrue(agent.master_ownership_claim("我是你的主人"))

    def test_third_person_master_drops_address_correction(self):
        got, log = quiet(agent.strip_unprompted_master,
                         "叫我阮·梅就好。回来了就先坐下，喝口水。", "主人回来啦", [])
        self.assertNotIn("叫我", got)
        self.assertIn("喝口水", got)
        self.assertIn("[删句]", log)
        got, _ = quiet(agent.strip_unprompted_master,
                       "我不属于谁，叫我的名字就好。累了就早点歇着。", "主人今天累坏了", [])
        self.assertEqual(got, "累了就早点歇着。")

    def test_real_address_keeps_correction(self):
        got, _ = quiet(agent.strip_unprompted_master,
                       "这个称呼我不接，叫我阮·梅就好。回来了就歇会儿。", "主人，我回来了", [])
        self.assertIn("叫我阮·梅", got)
        own, _ = quiet(agent.strip_unprompted_master,
                       "叫我阮·梅就好。我不属于任何人。你想说什么？", "我是你的主人", [])
        self.assertNotIn("叫我阮·梅", own)
        self.assertIn("不属于任何人", own)

    def test_third_person_master_forces_rewrite_note(self):
        fake, calls = reviewer({}, "回来了就先坐下，喝口水。")
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, {}, "主人回来啦",
                           "叫我阮·梅就好。回来了就先坐下。", history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("用「主人」称呼他自己", calls[1]["messages"][1]["content"])
        self.assertNotIn("叫我", got)

    def test_persona_rule_covers_third_person(self):
        # r107 A3: the old example 「主人回来啦」 primed replies with 「你回来了」;
        # the rule now uses a non-arrival example and forbids filling in his situation.
        text = agent.ruanmei_setting_text()
        self.assertIn("用「主人」称呼他自己", text)
        self.assertIn("主人今天累坏了", text)
        self.assertNotIn("主人回来啦", text)


class DocumentRelationTests(unittest.TestCase):
    def test_prompts_leave_relation_and_gender_blank(self):
        # r145 P2: the relation is left out, never a 「关系：＿＿」 slot.
        self.assertIn("他没说就不写这一项", agent.USER_SITE_FACTS_NOTE)
        self.assertNotIn("＿＿", agent.USER_SITE_FACTS_NOTE)
        self.assertIn("姐妹", agent.USER_SITE_FACTS_NOTE)
        self.assertIn("他没说就不写这一项", agent.WRITING_GUIDANCE)
        self.assertIn("性别", agent.ruanmei_setting_text())

    def test_invented_relation_reaches_the_rewrite(self):
        fake, calls = reviewer({"user_fact_invented": True},
                               "委托书\n委托人：本人\n受托人：某某\n与委托人关系：＿＿")
        with patch.object(agent, "model_chat", fake):
            quiet(agent.apply_persona_review, {}, "帮我写一份委托书，让家里人替我取快递",
                  "委托书\n委托人：本人\n受托人：某某\n与委托人关系：姐妹",
                  history=[], turn_kind="writing_request")
        review_system = calls[0]["messages"][0]["content"]
        self.assertIn("性别", review_system)
        self.assertIn("关系类型或性别", calls[1]["messages"][1]["content"])


class BoundaryGramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        retrieval.load_cards()

    def test_cross_word_bigrams_are_not_query_evidence(self):
        pairs = retrieval._content_pairs("星核是谁放进开拓者身体里的？")
        self.assertNotIn("者身", pairs)
        self.assertNotIn("进开", pairs)
        self.assertIn("开拓", pairs)
        self.assertIn("身体", pairs)
        grams = retrieval._query_grams("星核是谁放进开拓者身体里的？")
        self.assertNotIn("者身", grams)
        self.assertNotIn("者身体", grams)
        # A gram across a word edge that the corpus continues (家族|邀请 →
        # 「族邀请」) is still evidence.
        self.assertIn("族邀", retrieval._content_pairs(
            "家族邀请列车组去参加谐乐大典，列车组是什么身份？"))

    def test_fact_card_survives_an_incidental_bigram(self):
        # 「开拓者身上」 written literally is a genuine phrase match for the card
        # that says 「开拓者身上」, so it is not part of this rule.
        for q in ("星核是谁放进开拓者身体里的？", "开拓者体内的星核是怎么来的？",
                  "空间站遇袭那天，开拓者身上发生了什么？"):
            ids = [card.get("id") for card in retrieval.retrieve(q)]
            self.assertIn("entry:OFF-DEV-31", ids, (q, ids))


if __name__ == "__main__":
    unittest.main()
