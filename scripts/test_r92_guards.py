"""r92 (r92 plan W1-W5): the guard only subtracts.  T4 cuts a binding only
when the corpus contradicts it; a rewrite that adds a fact is dropped; a
retry that lost half of the first answer gets that half back; a quote of
her own line fetches the story cards whatever the router says; 「没有可靠
记录」 is swapped literally.  All samples are written for this file; none
come from a sealed question set."""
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

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}


def reviewer(flags, rewrite):
    def fake(cfg, payload, timeout=60):
        if "角色一致性" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        value = func(*args, **kwargs)
    return value, out.getvalue()


class T4SubtractOnlyTests(unittest.TestCase):
    """W1: an unbacked binding is kept and logged; a contradicted one is cut."""

    def test_unbacked_peoples_are_kept(self):
        text = "仙舟上的长生种，仙舟人、持明族与狐人族都在其中。"
        card = agent.norm_text("仙舟的居民有狐人族和持明族等。")
        bindings = [{"name": "仙舟人", "bound_to": "长生种", "quote": ""}]
        with patch.object(agent, "_binding_supported", lambda *a: False), \
                patch.object(agent, "binding_contradicted", lambda *a: False):
            (got, names), log = quiet(agent._t4_cut_confirmed_only,
                                      text, bindings, card, "仙舟有哪些居民")
        self.assertEqual(got, text)
        self.assertEqual(names, [])
        self.assertIn("[T4存疑] 保留", log)

    def test_attested_club_number_is_kept(self):
        text = "俱乐部的创立者赞达尔为第1号。"
        bindings = [{"name": "赞达尔", "bound_to": "第1号", "quote": ""}]
        with patch.object(agent, "_binding_supported", lambda *a: False):
            (got, names), _ = quiet(agent._t4_cut_confirmed_only, text, bindings,
                                    agent.norm_text("天才俱乐部的会员"), "第1号是谁")
        self.assertEqual(got, text)
        self.assertEqual(names, [])

    def test_contradicted_number_is_still_cut(self):
        text = "黑塔性子急。黑塔是第81号会员，常年待在空间站。"
        bindings = [{"name": "黑塔", "bound_to": "第81号", "quote": ""}]
        (got, names), log = quiet(agent._t4_cut_confirmed_only, text, bindings,
                                  agent.norm_text("黑塔是天才俱乐部第83号会员。"),
                                  "黑塔是几号")
        self.assertEqual(names, ["黑塔"])
        self.assertNotIn("81", got)
        self.assertIn("黑塔性子急", got)

    def test_contradicted_place_is_still_cut(self):
        text = "她做事很稳。某位学者住在某座城里，一直没离开。"
        bindings = [{"name": "某位学者", "bound_to": "某座城", "quote": ""}]
        with patch.object(agent, "_binding_supported", lambda *a: False), \
                patch.object(agent, "binding_contradicted", lambda *a: True):
            (got, names), _ = quiet(agent._t4_cut_confirmed_only, text, bindings,
                                    agent.norm_text("某位学者常年在外游历。"), "她住哪")
        self.assertEqual(names, ["某位学者"])
        self.assertNotIn("某座城", got)


class RewriteAddsNothingTests(unittest.TestCase):
    """W2: a rewrite that adds a number, a name or a new claim is dropped."""

    TEXT = "持明族会蜕生转世，记忆随之淡去。仙舟人寿命漫长，却会受魔阴身困扰。"
    CARD = agent.norm_text(TEXT)
    CARDS = [{"id": "t", "title": "仙舟居民", "text": TEXT}]

    def test_trait_moved_to_another_people_is_flagged(self):
        added = agent._rewrite_new_facts(
            "仙舟人寿命漫长。", "仙舟人会蜕生转世，记忆随之淡去。",
            self.CARD, "仙舟人有什么特点", ["仙舟人"], cards=self.CARDS)
        self.assertTrue(any(item.startswith("断言:") for item in added), added)

    def test_pure_rewording_is_not_flagged(self):
        added = agent._rewrite_new_facts(
            "按资料说，仙舟人寿命漫长。", "仙舟人的寿命本就漫长。",
            self.CARD, "仙舟人有什么特点", ["仙舟人"], cards=self.CARDS)
        self.assertEqual(added, [])

    def test_new_number_is_flagged(self):
        added = agent._rewrite_new_facts("她来得很早。", "她第7个到。", "", "她什么时候到")
        self.assertIn("7", added)

    def test_rewrite_with_new_claim_is_discarded(self):
        cards = [{"id": "t", "title": "仙舟居民", "text":
                  "持明族会蜕生转世，记忆随之淡去。仙舟人寿命漫长，却会受魔阴身困扰。"}]
        answer = "游戏设定里，仙舟人寿命漫长。"
        fake = reviewer({"fourth_wall": True, "proper_nouns": ["仙舟人"],
                         "spans": ["游戏设定里，仙舟人寿命漫长。"]},
                        "仙舟人寿命漫长，还会蜕生转世，记忆随之淡去。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG, "仙舟人有什么特点？",
                             answer, history=[], turn_kind="lore", cards=cards)
        self.assertIn("[改写弃用]", log)
        self.assertNotIn("蜕生", got)
        self.assertIn("仙舟人寿命漫长", got)


class RetryMergeTests(unittest.TestCase):
    """W3: first and retry each hold half; the final answer holds both."""

    CARDS = [{"id": "t", "title": "测试", "text":
              "那段任务名为「梦的开场」。要先走完「异乡客」，再到达三十级才能进入。"}]

    def test_missing_half_comes_back(self):
        first = ("要先走完「异乡客」，再到达三十级才能进入。", {})
        second = ("那段任务名为「梦的开场」。", {})
        with patch.object(agent, "check_lore_answer", lambda *a, **k: {"ok": True}):
            (got, _), log = quiet(agent.merge_lore_attempts, first, second, second,
                                  self.CARDS, "那段任务叫什么，怎么进入")
        self.assertIn("梦的开场", got)
        self.assertIn("异乡客", got)
        self.assertIn("[重答合并]", log)

    def test_fabricating_side_contributes_nothing(self):
        first = ("要先走完「异乡客」才能进入。", {"unknown_terms": ["某个假名"]})
        second = ("那段任务名为「梦的开场」。", {})
        got, _ = quiet(agent.merge_lore_attempts, first, second, second,
                       self.CARDS, "那段任务叫什么")
        self.assertEqual(got, second)

    def test_merge_that_adds_unknown_term_is_rejected(self):
        first = ("要先走完「异乡客」才能进入。", {})
        second = ("那段任务名为「梦的开场」。", {})
        with patch.object(agent, "check_lore_answer",
                          lambda *a, **k: {"unknown_terms": ["异乡客"]}):
            got, _ = quiet(agent.merge_lore_attempts, first, second, second,
                           self.CARDS, "那段任务叫什么")
        self.assertEqual(got, second)


class OwnQuoteRoutingTests(unittest.TestCase):
    """W4: 「你说过……」 brings the story cards even on a casual route."""

    def test_cue_detection(self):
        self.assertTrue(agent.asks_about_own_quote("你说过「生命的意义在于自身」，这是什么意思"))
        self.assertTrue(agent.asks_about_own_quote("你曾说自己不会再在同一件事上犯错，真的吗"))
        self.assertFalse(agent.asks_about_own_quote("你说呢"))
        self.assertFalse(agent.asks_about_own_quote("你说过你喜欢下雨吗"))
        self.assertFalse(agent.asks_about_own_quote("今天天气不错"))

    def test_casual_route_still_fetches_cards(self):
        calls = []

        def fake_context(question):
            calls.append(question)
            return "", [{"id": "x", "title": "t", "text": "某句原话。"}]

        cards = []
        with patch.object(agent, "world_lore_context", fake_context):
            quiet(agent.compose_chat_system, [], "你曾说自己不会再在同一件事上犯错，真的吗",
                  None, lore_cards=cards, turn_kind="casual")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(cards), 1)
        calls.clear()
        plain = []
        with patch.object(agent, "world_lore_context", fake_context):
            quiet(agent.compose_chat_system, [], "今天有点累", None,
                  lore_cards=plain, turn_kind="casual")
        # r141 P1: retrieval runs on every turn; a plain chat line keeps no card.
        self.assertEqual(plain, [])


class NoRecordWordingTests(unittest.TestCase):
    """W5: literal swap, no model call; 「我记得」 is untouched."""

    def test_no_reliable_record_is_swapped(self):
        got, _ = quiet(agent.strip_citation_register, "关于那支军团，我没有可靠记录。")
        self.assertNotIn("记录", got)
        self.assertIn("关于那支军团", got)

    def test_record_shows_opener_is_dropped(self):
        got, _ = quiet(agent.strip_citation_register, "记录显示，她来自远方。")
        self.assertEqual(got, "她来自远方。")

    def test_memory_words_are_untouched(self):
        for text in ("我记得那天下雨。", "实验没有记录在案。", "她在记录数据。"):
            got, _ = quiet(agent.strip_citation_register, text)
            self.assertEqual(got, text)


if __name__ == "__main__":
    unittest.main()
