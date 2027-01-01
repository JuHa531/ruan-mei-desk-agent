"""12-27：日常档案，以及闲聊里的「记下了」不当成答应记日程。"""
import datetime
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import daily_life
import todo
from planner import Planner

TEXT = """# 题
> 说明
## 身世梗概
- 家乡很远。（官方）
## 一向如此
- 不会骑车。（自拟）
- 会弹阮。（官方，苏州博物馆联动）
## 近来手边的事
- 甲。（自拟）
- 乙。
- 丙。
- 丁。
- 戊。
"""


class DailyLife(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".md")
        os.close(fd)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(TEXT)
        self.addCleanup(os.remove, self.path)

    def test_source_notes_are_not_shown(self):
        text = daily_life.block(path=self.path)
        self.assertIn("会弹阮。", text)
        self.assertNotIn("自拟", text)
        self.assertNotIn("官方", text)

    def test_past_only_when_asked_about_her(self):
        self.assertNotIn("家乡很远", daily_life.block(path=self.path))
        self.assertIn("家乡很远", daily_life.block(past=True, path=self.path))

    def test_facts_turn_gets_no_daily_life(self):
        story = [{"kind": "story_para"}]
        self.assertEqual(daily_life.wanted("casual", False, [], []), (True, False))
        self.assertEqual(daily_life.wanted("lore", True, [], []), (True, True))
        self.assertEqual(daily_life.wanted("lore", True, [], story), (False, True))
        self.assertEqual(daily_life.wanted("lore", False, [], []), (False, False))
        self.assertEqual(daily_life.wanted("lore", True, ["句"], story), (False, False))

    def test_habits_come_even_with_a_story_card(self):
        story = [{"kind": "story_para"}]
        for q in ("你会弹什么乐器吗？", "你一般几点睡？", "你迷过路吗？", "你养宠物吗？"):
            self.assertTrue(daily_life.wanted("lore", True, [], story, q)[0], q)
        for q in ("你失去过重要的人吗？", "俱乐部的联络函，你是头一回扔掉，还是早就扔过？"):
            self.assertFalse(daily_life.wanted("lore", True, [], story, q)[0], q)
        self.assertFalse(daily_life.wanted("lore", True, [], story, "你小时候喜欢什么？", True)[0])

    def test_things_at_hand_only_when_asked_and_once(self):
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("## 近来手边的事\n- 一排蕨类幼苗。\n")
        day = datetime.date(2026, 12, 27)
        self.assertNotIn("近来手边", daily_life.block(question="外面下雨了。", today=day, path=self.path))
        self.assertIn("近来手边", daily_life.block(question="你最近在忙什么？", today=day, path=self.path))
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("## 近来手边的事\n- 一排蕨类幼苗，长得慢。\n")
        self.assertEqual(daily_life.block(question="给我讲讲。", said="我在看那排蕨类幼苗。", path=self.path), "")

    def test_same_all_day_and_moves_on(self):
        items = list("甲乙丙丁戊")
        day = datetime.date(2026, 12, 27)
        self.assertEqual(daily_life.lately(items, day), daily_life.lately(items, day))
        seen = set()
        for k in range(5):
            got = daily_life.lately(items, day + datetime.timedelta(days=k))
            self.assertEqual(len(set(got)), 3)
            seen |= set(got)
        self.assertEqual(seen, set(items))

    def test_missing_file_gives_nothing(self):
        self.assertEqual(daily_life.block(past=True, path=self.path + ".none"), "")


class ByHeart(unittest.TestCase):
    def test_small_talk(self):
        for said in ("晚安。", "你会忘了我吗？", "你脸红了吗？", "阮梅，我想你了。", "那说好了。"):
            self.assertTrue(todo.small_talk(said), said)

    def test_anything_to_be_done_is_still_checked(self):
        for said in ("明天交报告", "牛奶没了，得买", "三点开会", "帮我记着还书", "别让我忘了", "周五有考试", "四点叫我"):
            self.assertFalse(todo.small_talk(said), said)

    def test_her_words_against_an_empty_list(self):
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder)
            heart = "晚安。你这一晚上说的话，我记下了。"
            self.assertFalse(todo.untrue(planner, heart, False, False, False, "晚安。"))
            self.assertTrue(todo.untrue(planner, "好，我记下了。", False, False, False, "牛奶没了，得买"))
            self.assertTrue(todo.untrue(planner, "晚安。明早七点我会叫你。", False, False, False, "晚安。"))


if __name__ == "__main__":
    unittest.main()
