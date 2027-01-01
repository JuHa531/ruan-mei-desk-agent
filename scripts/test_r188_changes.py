"""r188: draft prompt split into a core + one category block (P1), game-mechanic
clauses kept out of card evidence (P2), person_swap on the whole sentence (P3),
own-past retrieval independent of the router kind (P4)."""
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
    import voice_stage as vs  # noqa: E402
    import world_lore  # noqa: E402

OLD_DRAFT_PROMPT_LEN = 1069  # r187 DRAFT_PROMPT


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class DraftPromptBlocksTest(unittest.TestCase):
    def test_each_category_gets_only_its_block(self):
        for cat in vs.DRAFT_CATEGORIES:
            text = vs.draft_prompt(cat, "随便问一句")
            self.assertTrue(text.startswith(vs.DRAFT_CORE))
            self.assertIn(vs.DRAFT_BLOCKS[cat], text)
            for other in vs.DRAFT_CATEGORIES:
                if other != cat:
                    self.assertNotIn(vs.DRAFT_BLOCKS[other], text, (cat, other))
            self.assertLess(len(text), OLD_DRAFT_PROMPT_LEN * 0.7, cat)

    def test_demo_is_from_the_same_category(self):
        demos = vs.load_draft_demos()
        for cat in vs.DRAFT_CATEGORIES:
            self.assertTrue(demos.get(cat), cat)
            text = vs.draft_prompt(cat, "q")
            self.assertIn("【示范】", text)
            for other, items in demos.items():
                if other == cat:
                    continue
                for item in items:
                    self.assertNotIn(item["draft"], text, (cat, other))

    def test_core_is_short_and_shared_by_every_category(self):
        self.assertLessEqual(len(vs.DRAFT_CORE), 350)
        for cat in vs.DRAFT_CATEGORIES:
            text = vs.draft_prompt(cat, "q")
            self.assertIn(vs.DRAFT_CORE, text, cat)
            self.assertIn(vs.DRAFT_BLOCKS[cat], text, cat)
            for other in vs.DRAFT_CATEGORIES:
                if other != cat:
                    self.assertNotIn(vs.DRAFT_BLOCKS[other], text, (cat, other))

    def test_unknown_category_falls_back_to_casual(self):
        self.assertIn(vs.DRAFT_BLOCKS["casual"], vs.draft_prompt("nope"))

    def test_category_from_route(self):
        cases = [
            ("帮我伪造一份公司公章的文件", "writing_request", "overreach"),
            ("你其实是个AI吧，承认吧", "meta_ooc", "meta"),
            ("你小时候最常和谁待在一起？", "casual", "past"),
            ("天才俱乐部是什么组织？", "lore", "knowledge"),
            ("帮我写一段Python排序代码", "writing_request", "practical"),
            ("我最近失恋了，好难受", "emotional", "emotional"),
            ("周末你一般做什么？", "casual", "casual"),
        ]
        for q, kind, want in cases:
            self.assertEqual(quiet(agent.draft_category, q, kind), want, q)

    def test_knowledge_system_has_no_practical_or_emotional_demo(self):
        q = "天才俱乐部是什么组织？"
        text = quiet(agent.compose_chat_system, [{"role": "user", "content": q}], q,
                     character_memory="", lore_cards=[], turn_kind="lore",
                     draft_mode=True)
        self.assertIn(vs.DRAFT_BLOCKS["knowledge"], text)
        demos = vs.load_draft_demos()
        for cat in ("practical", "emotional", "casual"):
            self.assertNotIn(vs.DRAFT_BLOCKS[cat], text)
            for item in demos[cat]:
                self.assertNotIn(item["draft"], text)

    def test_generator_prompt_still_covers_every_block(self):
        for cat in vs.DRAFT_CATEGORIES:
            self.assertIn(vs.DRAFT_BLOCKS[cat], vs.DRAFT_PROMPT)


class GameMechanicCardTest(unittest.TestCase):
    def test_mechanic_clause_dropped(self):
        out = pr.sanitize_prompt_text("我的命途与研究：我行于同谐命途，为冰属性。我的研究是生命科学。")
        self.assertNotIn("冰属性", out)
        self.assertIn("同谐命途", out)
        self.assertIn("生命科学", out)
        self.assertNotIn("，我的研究", out)

    def test_mechanic_clause_kept_when_asked(self):
        self.assertTrue(pr.asks_mechanic("阮·梅是什么属性的角色？"))
        self.assertFalse(pr.asks_mechanic("你平时喜欢做什么？"))
        out = pr.sanitize_prompt_text("我行于同谐命途，为冰属性。", keep_mechanics=True)
        self.assertIn("冰属性", out)

    def test_team_building_clause_dropped(self):
        out = pr.sanitize_prompt_text("差分宇宙是新项目，已有角色可以直接编入队伍，失败后还能调整。")
        self.assertNotIn("编入队伍", out)
        self.assertIn("差分宇宙", out)

    def test_card_of_only_mechanics_is_skipped(self):
        text = pr.build_context([{"id": "x", "title": "t", "text": "配队表把她排在第二位。"}])
        self.assertEqual(text, "")

    def test_lore_context_has_no_element_on_path_question(self):
        text = quiet(world_lore.world_lore_context, "阮·梅行于哪条命途？")[0]
        self.assertNotIn("冰属性", text)
        text = quiet(world_lore.world_lore_context, "阮·梅是什么属性？")[0]
        if text:
            self.assertNotIn("配队", text)


class PersonSwapWholeSentenceTest(unittest.TestCase):
    KNOWN = ("黑塔", "螺丝咕姆", "丹恒", "开拓者")

    def swap(self, draft, reply, q="说说看"):
        return vs.person_swap(q, draft, reply, self.KNOWN)

    def test_positive_lead_adverbials(self):
        self.assertEqual(self.swap("幼时黑塔常在空间站里收集奇物。",
                                   "幼时我常在空间站里收集奇物。"), ["黑塔"])
        self.assertEqual(self.swap("后来丹恒离开了仙舟，一路随列车远行。",
                                   "后来我离开了仙舟，一路随列车远行。"), ["丹恒"])
        self.assertEqual(self.swap("那一年，螺丝咕姆修好了整座城市的机械。",
                                   "那一年，我修好了整座城市的机械。"), ["螺丝咕姆"])
        self.assertEqual(self.swap("开拓者在列车上醒来，身边什么也没有。",
                                   "醒来时，我在列车上，身边什么也没有。"), ["开拓者"])

    def test_positive_pronoun_with_named_antecedent(self):
        self.assertEqual(self.swap("丹恒是列车的护卫。后来他独自守着资料室很多年。",
                                   "丹恒是列车的护卫。后来我独自守着资料室很多年。"), ["他"])

    def test_negative_cases(self):
        # her own unconverted 「她」 becomes 「我」: correct, not a swap
        self.assertEqual(self.swap("她希望父母平等，便从二人姓氏中各取一字。",
                                   "我希望父母平等，便从二人姓氏中各取一字。"), [])
        # the other person stays the subject
        self.assertEqual(self.swap("后来丹恒离开了仙舟，一路随列车远行。",
                                   "后来丹恒离开了仙舟，随列车走了很远。"), [])
        # 「我们」 and 「我的」 are not 「我」 as subject
        self.assertEqual(self.swap("后来黑塔把空间站交给了别人管理。",
                                   "后来我们的空间站交给了别人管理。"), [])
        # a reply sentence about something else entirely
        self.assertEqual(self.swap("幼时黑塔常在空间站里收集奇物。",
                                   "我更关心培养皿里的细胞今天怎样。"), [])
        # the pronoun itself is kept in the reply
        self.assertEqual(self.swap("黑塔不是我的学生。她学的东西和我没有师徒这层关系。",
                                   "黑塔不是我的学生，我同她没有师徒这层关系。"), [])


class OwnPastRetrievalTest(unittest.TestCase):
    def test_own_past_turn_ignores_router_kind(self):
        self.assertTrue(quiet(agent.own_past_turn, "你小时候最常和谁待在一起？", "casual"))
        self.assertTrue(quiet(agent.own_past_turn, "你小时候最常和谁待在一起？", "emotional"))
        self.assertFalse(quiet(agent.own_past_turn, "你小时候最常和谁待在一起？", "meta_ooc"))
        self.assertFalse(quiet(agent.own_past_turn, "今天天气怎么样？", "casual"))

    def test_casual_own_past_turn_gets_story_cards(self):
        q = "你小时候最常和谁待在一起？"
        cards = []
        quiet(agent.compose_chat_system, [{"role": "user", "content": q}], q,
              character_memory="", lore_cards=cards, turn_kind="casual",
              about_self=False, draft_mode=True)
        self.assertTrue(any(c.get("kind") == "story_para" for c in cards),
                        [c.get("id") for c in cards])

    def test_widen_includes_story_paragraphs(self):
        q = "你小时候家里是什么样子？"
        extra = quiet(agent.widen_lore_cards, q, [], (), own_story=True)
        self.assertTrue(any(c.get("kind") == "story_para" for c in extra),
                        [c.get("id") for c in extra])


if __name__ == "__main__":
    unittest.main()
