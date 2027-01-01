"""12-27：「今天下午四点叫我」，说这话时四点已经过了。"""
import datetime
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import todo
from planner import Planner

NOW = datetime.datetime(2026, 12, 27, 17, 52)
ASK = "今天下午四点提醒我去取快递。"


class PastHour(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.planner = Planner(folder.name, now=lambda: NOW)

    def test_hours_behind(self):
        for said in (ASK, "今天16:00叫我起床", "今天四点叫我", "今早八点叫我", "今天下午5:30提醒我开会", "今天中午十二点提醒我吃饭",
                     "把提醒改成今天下午四点"):
            self.assertTrue(todo.past_today(said, NOW), said)

    def test_hours_ahead_or_other_talk(self):
        for said in ("今天晚上九点提醒我收衣服", "今天八点叫我", "今晚十二点叫我", "今晚一点叫我", "今天18:00叫我", "下午四点提醒我取快递",
                     "明天下午四点叫我", "每天下午四点叫我", "今天下午四点你怎么没叫我", "今天下午四点的提醒响了吗？", "今天下午四点我去取了快递"):
            self.assertIsNone(todo.past_today(said, NOW), said)

    def test_the_words(self):
        past = todo.past_today(ASK, NOW)
        self.assertEqual(past[:2], ("今天下午四点", "明天下午四点"))
        self.assertEqual(todo.past_line(past), "今天下午四点已经过了，这一条还没有设。要我改成明天下午四点提醒你吗？")
        self.assertTrue(todo.past_told(past, todo.past_line(past)))

    def test_neither_tool_sets_it(self):
        for at, date in (("16:00", "2026-12-28"), ("16:00", ""), ("2026-12-28 16:00", "2026-12-28")):
            self.assertIn("已经过了", todo.reminder_wrong_day(self.planner, {"action": "add", "text": "取快递", "at": at, "date": date}, ASK, [ASK]))
        out = todo.run_todo(self.planner, {"action": "add", "items": [{"text": "16:00 去取快递", "date": "2026-12-28", "remind": "2026-12-28 16:00"}]}, ASK, [ASK])
        self.assertIn("已经过了", out)
        self.assertEqual(self.planner.tasks(), [])

    def test_another_hour_in_the_same_message(self):
        said = "今天下午四点提醒我取快递，晚上九点提醒我收衣服"
        self.assertFalse(todo.reminder_wrong_day(self.planner, {"action": "add", "text": "收衣服", "at": "21:00", "date": "2026-12-27"}, said, [said]))

    def test_his_yes_sets_tomorrow(self):
        for said in ("好", "行，明天吧", "好，明天下午四点"):
            args = {"action": "add", "text": "去取快递", "at": "16:00", "date": "2026-12-28"}
            recent = [ASK, said, todo.past_line(todo.past_today(ASK, NOW))]
            self.assertFalse(todo.reminder_wrong_day(self.planner, args, said, recent), said)
            self.assertEqual(todo.day_put_right(args["text"], args["date"], said, recent, NOW), "2026-12-28", said)

    def test_his_answer_is_heard(self):
        for asked, offer in ((ASK, todo.past_line(todo.past_today(ASK, NOW))), ("今早八点提醒我吃药。", "今早八点已经过了，还没有设。要我改成明早八点吗？")):
            def turn(answer):
                history = [{"role": "user", "content": asked}, {"role": "assistant", "content": offer}, {"role": "user", "content": answer}]
                return todo.is_list_turn(answer, history, [])
            for answer in ("好", "可以", "嗯", "改吧", "是的", "当然", "那就明天", "ok", "设吧"):
                self.assertTrue(turn(answer), answer)
            for answer in ("不用了", "算了", "不要", "我饿了", "是吗？"):
                self.assertFalse(turn(answer), answer)

    def test_what_may_stand(self):
        past = todo.past_today(ASK, NOW)
        for text in ("四点已经过去了，还没替你设。要改到明天下午四点吗？", "现在快六点了，今天的四点已经过了。明天下午四点再叫你，好吗？"):
            self.assertTrue(todo.past_told(past, text), text)
        for text in ("好，四点我叫你。", "四点已经过了，我给你设到明天了，好吗？", "刚才没有改成。", "今天四点已经过了。改到明天下午四点，还是换个时间？", "四点过了。提醒已经设好了，还要别的吗？"):
            self.assertFalse(todo.past_told(past, text), text)

    def test_the_bell_will_call_him(self):
        for text in ("好，你睡。到点我会让那个每日的提醒去叫你。", "提醒会叫你的。"):
            self.assertTrue(todo.untrue(self.planner, text, False, False, False, "好，那我睡了。"), text)
        for text in ("提醒不会叫你，还没设。", "要不要设个提醒叫你？", "我没有设提醒。"):
            self.assertFalse(todo.untrue(self.planner, text, False, False, False, "好，那我睡了。"), text)


if __name__ == "__main__":
    unittest.main()
