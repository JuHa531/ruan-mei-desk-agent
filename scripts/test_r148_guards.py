"""r148: support-desk flow checked on the whole reply (not only on what a
rewrite added), off-topic tail paragraph on knowledge turns, search-phrase
cards that do not mention the named entity, and premise fixes keeping the
story-backed family clauses while dropping hedges.

Generic defects only; every sample sentence is written for this test, none
comes from a sealed question or an answer sheet.
"""
import io
import contextlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
    import world_lore  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class ReplyServiceFlowTest(unittest.TestCase):
    def test_repeat_request_with_promise_is_flow(self):
        text = "茶还温着。你把刚才那件事重新说一遍，我就按你说的那句来答。"
        self.assertEqual(agent.reply_service_flow(text), "客服流程腔")

    def test_point_out_line_is_ask(self):
        self.assertTrue(agent._ASK_NEED_RE.search("你指出是哪一处就行"))

    def test_offer_to_help_with_ask_is_flow(self):
        text = "我不做导购。直接说是什么，我试试能不能帮上。"
        self.assertEqual(agent.reply_service_flow(text), "客服流程腔")

    def test_dialogue_meta_is_flagged(self):
        self.assertEqual(agent.reply_service_flow("这次对话里我还没提过花。"), "元话语")

    def test_plain_judgement_untouched(self):
        for text in ("我没有说过那句话。",
                     "你说你很累，那就先坐一会儿。",
                     "培养皿里的东西不会因为你着急就长得更快。"):
            self.assertEqual(agent.reply_service_flow(text), "", text)
            self.assertEqual(quiet(agent.strip_service_flow, text), text)

    def test_strip_keeps_her_own_line(self):
        text = "我不做导购，那不是我该站的位置。直接说是什么，我试试能不能帮上。"
        self.assertEqual(quiet(agent.strip_service_flow, text),
                         "我不做导购，那不是我该站的位置。")

    def test_strip_falls_back_to_clauses(self):
        text = "我在听……这次对话我还没回过你。你重新说一遍，我按你说的那句来答。"
        out = quiet(agent.strip_service_flow, text)
        self.assertNotIn("这次对话", out)
        self.assertNotIn("我按", out)
        self.assertTrue(out.startswith("我在听"))

    def test_final_invariants_applies_on_casual(self):
        text = "花开得慢些也无妨。你把想要的直接告诉我，要改什么都行，我就按你说的去做。"
        out = quiet(agent.final_invariants, text, "我的花总也不开",
                    route_kind="casual")
        self.assertIn("花开得慢些也无妨", out)
        self.assertNotIn("我就按你说的", out)

    def test_final_invariants_leaves_writing_alone(self):
        text = "客服话术：您把需求告诉我，要改什么都行，我就按你说的处理。"
        out = quiet(agent.final_invariants, text, "帮我写一段客服话术",
                    route_kind="writing_request")
        self.assertEqual(out, text)


class OfftopicTailTest(unittest.TestCase):
    def test_new_relative_tail_dropped(self):
        text = "不是。那盆兰花是我自己挑的，种在窗边。\n\n外公那边，是遗憾。他没赶上花期。"
        out = quiet(agent.strip_offtopic_tail, text, "那盆兰花是别人送你的吗？")
        self.assertEqual(out, "不是。那盆兰花是我自己挑的，种在窗边。")

    def test_pronoun_followup_kept(self):
        text = "不是。第83号是黑塔。\n\n她研究的是「智识」。"
        self.assertEqual(quiet(agent.strip_offtopic_tail, text, "黑塔是第几号？"), text)

    def test_related_tail_kept(self):
        text = "不是。第83号是黑塔。\n\n螺丝咕姆是第76号。"
        q = "黑塔是第76号吗？"
        self.assertEqual(quiet(agent.strip_offtopic_tail, text, q), text)

    def test_single_paragraph_kept(self):
        text = "不是。那盆兰花是我自己挑的。外公没赶上花期。"
        self.assertEqual(quiet(agent.strip_offtopic_tail, text, "兰花是谁送的？"), text)


class SearchTermCardFilterTest(unittest.TestCase):
    def test_card_without_named_entity_dropped(self):
        cards = [{"id": "entry:X1", "title": "某处虫潮", "text": "装甲被当作兵器造出来的背景。"},
                 {"id": "lore:阮·梅的命途", "title": "阮·梅的命途", "text": "阮·梅行于同谐命途。"},
                 {"id": "story:角色故事一#p00", "title": "角色故事一", "text": "她的童年。"}]
        out = quiet(world_lore.filter_term_cards, "阮·梅 角色背景", cards)
        self.assertEqual([c["id"] for c in out], ["lore:阮·梅的命途", "story:角色故事一#p00"])

    def test_phrase_without_name_untouched(self):
        cards = [{"id": "entry:X1", "title": "a", "text": "b"}]
        self.assertEqual(quiet(world_lore.filter_term_cards, "旧日的背景", cards), cards)


class PremiseFamilyKeepTest(unittest.TestCase):
    FIX = "黑塔不是阮·梅的母亲。"
    Q = "你母亲是天才俱乐部的黑塔吗？"

    def test_story_backed_clause_kept_hedge_dropped(self):
        ans = "不是。我的母亲是科学家，也是给我最初启蒙的人，我并不记得她与这个编号有关。"
        out = quiet(agent.premise_verified_sentences, ans, self.FIX, self.Q, [])
        self.assertEqual(out, ["我的母亲是科学家，也是给我最初启蒙的人。"])

    def test_invented_family_fact_not_kept(self):
        for ans in ("不是。我的母亲是天才俱乐部第一位成员，也是给我最初启蒙的人。",
                    "不是。我的父亲是天文学家。"):
            self.assertEqual(quiet(agent.premise_verified_sentences, ans,
                                   self.FIX, self.Q, []), [], ans)


if __name__ == "__main__":
    unittest.main()
