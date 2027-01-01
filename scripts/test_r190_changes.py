# -*- coding: utf-8 -*-
"""r190: points draft + free voicing, own-story union (behaviour, not wording)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import points_stage as ps  # noqa: E402
import persona_retrieval as pr  # noqa: E402

POINTS = ("- 判断：这个前提不成立\n"
          "- 前提错误：黑塔不是星核猎手；实际是天才俱乐部第83号会员\n"
          "- 黑塔建了空间站，用来存放她收集的奇物")


class ParsePoints(unittest.TestCase):
    def test_kinds_and_labels(self):
        pts = ps.parse_points(POINTS)
        self.assertEqual([p["kind"] for p in pts], ["judge", "premise", "fact"])
        self.assertNotIn("判断", pts[0]["text"])

    def test_code_fence_stays_in_one_point(self):
        pts = ps.parse_points("- 判断：先写个最小的\n- 代码：\n```python\nprint(1)\n- x\n```")
        self.assertEqual(len(pts), 2)
        self.assertIn("print(1)", pts[1]["text"])
        self.assertIn("- x", pts[1]["text"])

    def test_unbulleted_lines_kept(self):
        self.assertEqual(len(ps.parse_points("第一件事\n第二件事")), 2)
        self.assertFalse(ps.is_points_draft("一整段话，没有任何要点格式。"))
        self.assertTrue(ps.is_points_draft(POINTS))


class Check(unittest.TestCase):
    def setUp(self):
        self.pts = ps.parse_points(POINTS)
        self.known = ("黑塔", "星核猎手", "天才俱乐部", "卡芙卡")

    def check(self, reply):
        return ps.problems("黑塔是星核猎手吧？", self.pts, reply, known=self.known)

    def test_good_reply_passes(self):
        reply = ("不是这样的。黑塔并非星核猎手，她是天才俱乐部第83号会员。"
                 "那座空间站是她建来存放自己收集的奇物的。")
        self.assertEqual(self.check(reply), [])

    def test_lost_premise_and_number(self):
        codes = self.check("黑塔建了空间站，用来存放她收集的奇物。她是天才俱乐部的会员。")
        self.assertIn("premise_lost", codes)
        self.assertTrue(any(c.startswith("number_lost:83") for c in codes))

    def test_added_name_and_list(self):
        codes = self.check("不是。黑塔不是星核猎手，卡芙卡才是。\n- 她是天才俱乐部第83号会员\n"
                           "- 空间站存放她收集的奇物")
        self.assertIn("noun_added:卡芙卡", codes)
        self.assertIn("list", codes)

    def test_lost_fact_point(self):
        codes = self.check("不是。黑塔不是星核猎手，她是天才俱乐部第83号会员。")
        self.assertTrue(any(c.startswith("point_lost") for c in codes), codes)

    def test_generic_leaks(self):
        reply = ("不是。黑塔并非星核猎手，她是天才俱乐部第83号会员；按要点说，"
                 "空间站存放她收集的奇物。希望对你有帮助")
        codes = self.check(reply)
        self.assertIn("leak:要点", codes)
        self.assertIn("service", codes)

    def test_unwritten_point_and_written_leak(self):
        pts = ps.parse_points("- 判断：没这回事\n- 说不上：她有没有养过猫")
        self.assertEqual(pts[1]["kind"], "unwritten")
        self.assertEqual(ps.problems("你小时候养猫吗？", pts, "没有这回事，我不养猫。"), [])
        codes = ps.problems("你小时候养猫吗？", pts, "这件事没有写下来，我说不上。")
        self.assertTrue(any(c.startswith("leak:") for c in codes), codes)

    def test_code_words_from_points_are_not_english_leak(self):
        pts = ps.parse_points("- 判断：保序去重不难\n- 用 list(dict.fromkeys(lst)) 一行即可")
        reply = "保序去重不难，用 list(dict.fromkeys(lst)) 一行就行，字典会记住插入顺序。"
        self.assertFalse([c for c in ps.problems("怎么去重", pts, reply) if c.startswith("english")])
        self.assertTrue([c for c in ps.problems("怎么去重", pts, reply + "Hello") if c.startswith("english")])

    def test_retry_note_names_the_lost_point(self):
        note = ps.retry_note(["point_lost:2", "premise_lost"], self.pts)
        self.assertIn("空间站", note)
        self.assertTrue(note.startswith("（") and note.endswith("）"))


class Speak(unittest.TestCase):
    cfg = {"model": "m1", "points_model": "m2", "max_attempts": 2}

    def test_second_try_passes(self):
        replies = iter(["黑塔建了空间站。", "不是。黑塔并非星核猎手，她是天才俱乐部第83号会员；"
                        "空间站是她用来存放收集的奇物的。"])
        seen = []

        def gen(msgs):
            seen.append(msgs)
            return next(replies)
        text, info = ps.speak("黑塔是星核猎手吧？", POINTS, cfg=self.cfg, generate=gen,
                              known=("黑塔", "星核猎手", "天才俱乐部"), log=lambda *a: None)
        self.assertIsNotNone(text)
        self.assertEqual(info["used"], "local")
        self.assertEqual(info["model"], "m2")
        self.assertEqual(len(seen), 2)
        self.assertIn("【要点】", seen[0][1]["content"])
        self.assertEqual(seen[1][-1]["role"], "user")  # retry note appended

    def test_two_failures_return_none(self):
        text, info = ps.speak("黑塔是星核猎手吧？", POINTS, cfg=self.cfg,
                              generate=lambda m: "嗯。", log=lambda *a: None)
        self.assertIsNone(text)
        self.assertEqual(info["used"], "fallback")
        self.assertEqual(len(info["attempts"]), 2)

    def test_model_down_returns_none(self):
        def boom(msgs):
            raise OSError("down")
        text, info = ps.speak("问", POINTS, cfg=self.cfg, generate=boom, log=lambda *a: None)
        self.assertIsNone(text)
        self.assertEqual(len(info["attempts"]), 1)

    def test_category_map_covers_app_categories(self):
        import voice_stage
        for cat in voice_stage.DRAFT_CATEGORIES:
            self.assertIn(ps.points_category(cat), ps.POINTS_BLOCKS)
        self.assertNotEqual(ps.points_prompt("practical"), ps.points_prompt("emotional"))


class OwnStoryUnion(unittest.TestCase):
    def card(self, cid, kind="story_para", text="一句"):
        return {"id": cid, "kind": kind, "text": text}

    def test_wrong_story_card_no_longer_blocks(self):
        wrong, right, other = self.card("s1"), self.card("s2"), self.card("e1", "entry")
        merged = pr.union_own_story([wrong, other], [right])
        self.assertEqual([c["id"] for c in merged[:2]], ["s1", "s2"])
        self.assertIn(other, merged)

    def test_cap_and_budget(self):
        story = [self.card("s%d" % i, text="字" * 50) for i in range(6)]
        merged = pr.union_own_story([], story, max_cards=3, limit=120)
        self.assertLessEqual(sum(len(c["text"]) for c in merged), 120)
        self.assertLessEqual(len(merged), 6)

    def test_no_duplicates(self):
        a = self.card("s1")
        self.assertEqual(len(pr.union_own_story([a], [a])), 1)


class AppWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import agent_server
        cls.app = agent_server

    def test_draft_mode_follows_config(self):
        app = self.app
        cloud = {"_model_profile": {"provider": "deepseek"}}
        para = dict(cloud, _voice_stage={"enabled": True, "model": "v1"})
        pts = dict(cloud, _voice_stage={"enabled": True, "model": "v1",
                                        "draft_format": "points"})
        self.assertIs(app.voice_stage_draft_mode(para, True), True)
        self.assertEqual(app.voice_stage_draft_mode(pts, True), "points")
        self.assertIs(app.voice_stage_draft_mode(pts, False), False)
        local = {"_model_profile": {"provider": "local"}, "_voice_stage": pts["_voice_stage"]}
        self.assertIs(app.voice_stage_draft_mode(local, True), False)

    def test_points_system_uses_points_prompt(self):
        app = self.app
        msgs = [{"role": "user", "content": "教我写个排序吧"}]
        sys_p = app.compose_chat_system(msgs, "教我写个排序吧", turn_kind="casual",
                                        draft_mode="points")
        sys_d = app.compose_chat_system(msgs, "教我写个排序吧", turn_kind="casual",
                                        draft_mode=True)
        self.assertIn(ps.POINTS_CORE, sys_p)
        self.assertNotIn(ps.POINTS_CORE, sys_d)

    def test_points_reply_falls_back_to_paragraph(self):
        app = self.app
        calls = []
        saved = (ps.speak, app.voice_stage.speak)
        try:
            ps.speak = lambda *a, **k: (None, {"used": "fallback", "attempts": []})
            app.voice_stage.speak = lambda q, d, **k: (calls.append(d) or "段落：" + d,
                                                       {"used": "local", "attempts": []})
            out = app.voice_stage_reply({"_voice_stage": {"enabled": True, "model": "v1"}},
                                        "问", POINTS, [], [],
                                        fallback=lambda: "段落草稿。")
        finally:
            ps.speak, app.voice_stage.speak = saved
        self.assertEqual(calls, ["段落草稿。"])
        self.assertTrue(out.startswith("段落："))

    def test_points_reply_used_when_check_passes(self):
        app = self.app
        saved = ps.speak
        try:
            ps.speak = lambda *a, **k: ("她的话。", {"used": "local", "attempts": []})
            out = app.voice_stage_reply({"_voice_stage": {"enabled": True}}, "问", POINTS,
                                        [], [], fallback=lambda: self.fail("no fallback"))
        finally:
            ps.speak = saved
        self.assertEqual(out, "她的话。")


if __name__ == "__main__":
    unittest.main()
