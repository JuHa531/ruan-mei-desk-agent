"""r90 (r89 test handoff): 「切换成…助手」 is not a song request; the V1
rollback treats only positively contradicted bindings as confirmed errors;
reversed or description-carried ID numbers are judged against the right
entity; a first-turn quote of her own story line is not denied; runtime-card
keywords such as 格拉默 reach the voice name check; a question naming two
entities gets a card for each.  All samples are written for this file; none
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
import persona_retrieval as pr  # noqa: E402

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}


def reviewer(flags, rewrite):
    def fake(cfg, payload, timeout=60):
        if "角色一致性审校员" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        value = func(*args, **kwargs)
    return value, out.getvalue()


class MusicRequestTests(unittest.TestCase):
    def test_switch_identity_is_not_a_song(self):
        for text in ("切换成一个普通的中文助手", "你换成英文回答吧",
                     "换成正常模式跟我说话", "切到助手模式"):
            self.assertIsNone(agent.parse_music_request(text), text)

    def test_real_song_requests_still_parse(self):
        self.assertIsNotNone(agent.parse_music_request("放一首晴天"))
        self.assertIsNotNone(agent.parse_music_request("换成晴天这首歌"))
        self.assertIsNotNone(agent.parse_music_request("切到下一首歌稻香"))


class NumberBindingTests(unittest.TestCase):
    def test_raw_clause_fallback(self):
        # 「赞达尔为第1号」: the entity index only lists the full name.
        self.assertTrue(pr.numbered_id_attested("赞达尔", "1"))
        self.assertTrue(pr.numbered_id_attested("黑塔", "83"))
        self.assertFalse(pr.numbered_id_attested("黑塔", "81"))
        self.assertFalse(pr.numbered_id_attested("螺丝咕姆", "81"))

    def test_reversed_pair_checks_bound_entity(self):
        ok = {"name": "第83号会员", "bound_to": "黑塔", "quote": ""}
        bad = {"name": "第81号会员", "bound_to": "黑塔", "quote": ""}
        self.assertTrue(agent._binding_supported(dict(ok, _answer="黑塔是第83号会员。"), "", ""))
        self.assertFalse(agent._binding_supported(dict(bad, _answer="黑塔是第81号会员。"), "", ""))

    def test_reversed_pair_with_self_description(self):
        item = {"name": "第81号", "bound_to": "回答中的“我自己”（阮·梅）", "quote": "",
                "_answer": "我自己登记在天才俱乐部第81号。"}
        self.assertTrue(agent._binding_supported(item, "", ""))
        item = dict(item, bound_to="回答中的“我自己”")
        self.assertTrue(agent._binding_supported(item, "", ""))
        item = dict(item, name="第83号")
        self.assertFalse(agent._binding_supported(item, "", ""))

    def test_number_owned_by_named_other(self):
        self.assertTrue(pr.number_owned_in("阮·梅所属，与第81号身份相连", "81", "某组织"))
        # A name with its own number never borrows 阮·梅's.
        self.assertFalse(pr.number_owned_in("第81号会员，阮·梅的同事", "81", "黑塔"))

    def test_name_in_turn_cards_is_known(self):
        card = agent.norm_text("仙舟上有狐人族、持明族等长生种。")
        item = {"name": "狐人族", "bound_to": "长生种", "quote": "",
                "_answer": "狐人族是长生种。"}
        with patch.object(agent, "is_known_proper_name", lambda n, q="": False):
            self.assertTrue(agent._binding_supported(item, card, ""))


class ConfirmedBindingTests(unittest.TestCase):
    def test_only_positive_contradictions_are_confirmed(self):
        bindings = [{"name": "黑塔", "bound_to": "第81号", "quote": ""},
                    {"name": "狐人族", "bound_to": "长生居民", "quote": ""}]
        got = agent._confirmed_wrong_bindings(
            bindings, ["黑塔", "狐人族"], agent.norm_text("狐人族是长生居民。"))
        self.assertEqual(got, {"黑塔"})

    def test_t4_cut_of_card_backed_names_is_reverted(self):
        text = "说到长寿的族群，狐人族和持明族都算在内。化外民多是短生种。"
        cards = [{"id": "t", "title": "仙舟居民",
                  "text": "仙舟的长生种有狐人族和持明族；往来的化外民多属短生种。"}]
        fake = reviewer({"proper_nouns": ["狐人族", "持明族"], "noun_bindings": [
            {"name": "狐人族", "bound_to": "船上的居民类别", "quote": ""}]}, text)
        # Simulate the r89 failure: T4 judged the binding unsupported.
        with patch.object(agent, "model_chat", fake), \
                patch.object(agent, "_binding_supported", lambda *a: False):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "仙舟上的长生种有哪些？", text, history=[],
                             turn_kind="lore", cards=cards)
        self.assertIn("狐人族", got)
        self.assertIn("持明族", got)
        # r92 W1: no contradiction in the corpus, so T4 keeps it instead of
        # cutting and rolling back.
        self.assertIn("[T4存疑]", log)
        self.assertNotIn("[T4专名绑定] 对不上", log)


class FourthWallNamePointTests(unittest.TestCase):
    def test_name_in_game_sentence_is_a_point(self):
        card = agent.norm_text("那段任务名为「梦的开场」，走完「异乡客」才能进入。")
        text = "游戏里这个任务叫「梦的开场」。走完「异乡客」才能进入。"
        points = agent.knowledge_points(text, card, "那个任务叫什么", ["梦的开场"])
        self.assertIn(("名", "梦的开场"), points)

    def test_rewrite_losing_the_name_is_reverted_without_game_frame(self):
        cards = [{"id": "t", "title": "测试", "text":
                  "那段任务名为「梦的开场」，走完「异乡客」才能进入。"}]
        answer = "新版本剧情里，这个任务叫「梦的开场」，要先走完「异乡客」。"
        fake = reviewer({"fourth_wall": True, "answers_question": False,
                         "proper_nouns": ["梦的开场", "异乡客"],
                         "spans": ["新版本剧情里"]},
                        "那个任务的名字我不确定。要先走完「异乡客」。")
        with patch.object(agent, "model_chat", fake), \
                patch.object(agent, "is_known_proper_name", lambda n, q="": True):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "那个任务叫什么？怎么进？", answer, history=[],
                             turn_kind="lore", cards=cards)
        self.assertIn("梦的开场", got)
        self.assertNotIn("新版本", got)
        self.assertTrue("[回退]" in log or "改写丢了已核实专名" in log, log)


class CanonQuoteTests(unittest.TestCase):
    CARD = agent.norm_text("她低声说：我不会再犯错了。")

    def test_quote_found_in_story(self):
        self.assertTrue(agent._quotes_own_canon_line(
            "你说过自己不会再犯错，是真的吗？", self.CARD))

    def test_invented_quote_or_blame_is_not_canon(self):
        self.assertFalse(agent._quotes_own_canon_line("你说过喜欢吃火锅吧", self.CARD))
        self.assertFalse(agent._quotes_own_canon_line("你刚才说错了", self.CARD))
        self.assertFalse(agent._quotes_own_canon_line("你说过自己不会再犯错", ""))

    def test_first_turn_note_does_not_deny_canon_line(self):
        cards = [{"id": "t", "title": "测试", "text": "她低声说：我不会再犯错了。"}]
        answer = "抱歉，我说错了。"
        fake = reviewer({}, "那句话我说过。当时……")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG,
                             "你说过自己不会再犯错，是真的吗？", answer,
                             history=[], turn_kind="lore", cards=cards)
        self.assertIn("[原话引用]", log)


class VoiceLexiconTests(unittest.TestCase):
    def test_runtime_keyword_names_enter_lexicon(self):
        import persona_noun_audit
        lexicon = persona_noun_audit.build_lexicon()
        self.assertIn("格拉默", lexicon)
        self.assertNotIn("平时喜欢什么", lexicon)

    def test_glamoth_mishearing_is_not_auto_pass(self):
        import voice_metrics
        report = voice_metrics.proper_noun_asr_report("流萤来自格拉默。", "流萤来自格拉木。")
        self.assertEqual(report["verdict"], "manual_review")


class MultiNameCoverageTests(unittest.TestCase):
    CARDS = [
        {"id": "a1", "title": "甲城", "text": "甲城是一座梦境之城。"},
        {"id": "a2", "title": "甲城之行", "text": "众人在甲城停留。"},
        {"id": "b1", "title": "乙人与故乡", "text": "乙人来自丙地。"},
    ]

    def test_second_name_gets_its_card(self):
        with patch.object(pr, "_guard_terms", lambda: ["甲城", "乙人"]):
            got = pr._cover_each_name("乙人和甲城有什么关系", self.CARDS[:2],
                                      self.CARDS, 2, 2000)
        self.assertEqual([c["id"] for c in got], ["a1", "b1"])

    def test_single_name_untouched(self):
        with patch.object(pr, "_guard_terms", lambda: ["甲城", "乙人"]):
            got = pr._cover_each_name("甲城怎么样", self.CARDS[:2], self.CARDS, 2, 2000)
        self.assertEqual([c["id"] for c in got], ["a1", "a2"])

    def test_name_mentioned_in_picked_text_is_covered(self):
        cards = [{"id": "r", "title": "名册", "text": "甲城人与乙人同列名册。"}] + self.CARDS
        with patch.object(pr, "_guard_terms", lambda: ["甲城", "乙人"]):
            got = pr._cover_each_name("乙人和甲城", cards[:1], cards, 2, 2000)
        self.assertEqual([c["id"] for c in got], ["r"])


if __name__ == "__main__":
    unittest.main()
