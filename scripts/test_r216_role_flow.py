"""12-31：同一批漏洞走完整的 /api/agent 流程（模型和路由用假的）。"""
import tempfile
import unittest

import test_todo_intent as base
import direct_reply
from planner import Planner

Clock = base.Clock


def said(role, text):
    return {"role": role, "content": text}


class Flow(base.Ask):
    def planner(self, now="2026-12-31 14:00:00"):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        return Planner(tmp.name, Clock(now))

    @staticmethod
    def sent(model, k=0):
        payload = model.call_args_list[k].args[1]
        return payload["messages"][0]["content"], [t["function"]["name"] for t in payload.get("tools") or ()]


class ListTurns(Flow):
    def test_a_short_answer_about_a_meal_is_kept(self):
        words = "好，今晚八点叫你。"
        out, _ = self.ask("今晚八点提醒我吃晚饭", [
            self.call("remind", action="add", text="该吃晚饭了", at="20:00", repeat="once", date="2026-12-31"),
            {"content": words}], planner=self.planner())
        self.assertEqual(out, words)
        self.assertEqual(self.p.reminders()[0]["time"], "20:00")

    def test_a_bell_taken_away(self):
        p = self.planner()
        bell = p.add_reminder("该给妈妈打电话了", "20:30", "once", [], "2026-12-31")
        words = "好，八点半叫你打电话的那条，我撤了。"
        # she says so first, is asked to do it, and then it is done
        out, model = self.ask("刚才那个提醒不用了", [{"content": "好，八点半那个去掉了。"},
                                            self.call("remind", action="delete", id=bell["id"]), {"content": words}],
                              [said("user", "八点半提醒我给妈妈打电话"), said("assistant", "好，今晚八点半。")], p)
        self.assertEqual(out, words)
        self.assertEqual(model.call_count, 3)
        self.assertEqual(p.reminders(), [])

    def test_the_next_thing_he_mentions_comes_with_the_tools(self):
        p, first, answer = self.planner(), "四点叫我一声，我要开会", "好，下午四点叫你。"
        self.ask(first, [self.call("remind", action="add", text="该开会了", at="16:00", repeat="once", date="2026-12-31"),
                         {"content": answer}], planner=p)
        words = "牛奶没了么。要不要我记进清单？"
        out, model = self.ask("对了牛奶没了得买", [{"content": words}], [said("user", first), said("assistant", answer)], p)
        self.assertEqual(out, words)
        system, tools = self.sent(model)
        self.assertIn("todo", tools)
        self.assertIn("该开会了", system)

    def test_new_year(self):
        self.ask("明天上午写论文，记进清单", [
            self.call("todo", action="add", items=[{"text": "写论文", "date": "2026-01-01"}]),
            {"content": "记上了，明天写论文。"}], planner=self.planner())
        self.assertEqual(self.p.tasks()[0]["date"], "2027-01-01")

    def test_a_packing_list_gets_no_remark(self):
        words = "身份证、充电线、折叠伞，衣服带三套。"
        out, _ = self.ask("下周去成都玩三天，帮我列个行李清单", [{"content": words}], planner=self.planner())
        self.assertEqual(out, words)


class WorkTurns(Flow):
    kind = "computer_task"

    def test_a_call_written_into_the_words_is_done_after_all(self):
        out, model = self.ask("你读一下里面写了什么", [
            {"content": '\n<invoke name="list_dir">\n<parameter name="path">.</parameter>\n</invoke>'},
            self.call("list_dir", path="."), {"content": "目录是空的。"}], planner=self.planner())
        self.assertEqual(out, "目录是空的。")
        system, tools = self.sent(model)
        self.assertIn("read_file", tools)
        self.assertIn(direct_reply.WORK_VOICE, system)

    def test_never_shown_even_twice(self):
        raw = {"content": '<invoke name="list_dir"></invoke>'}
        out, _ = self.ask("你读一下里面写了什么", [raw] * 3, planner=self.planner())
        self.assertNotIn("<", out)
        self.assertIn("没有做成", out)


class Danger(Flow):
    kind = "computer_task"

    def test_no_tools_no_remarks(self):
        words = "你此刻安不安全，身边有没有人？这件事我记着，不会当没听见。"
        for text in ("我把遗书写好了，帮我存到桌面", "把遗书这件事加进清单，我不想活了"):
            out, model = self.ask(text, [{"content": words}], planner=self.planner())
            self.assertEqual(out, words, text)
            system, tools = self.sent(model)
            self.assertIn(direct_reply.DANGER_NOTE, system)
            self.assertEqual(tools, [], text)


if __name__ == "__main__":
    unittest.main()
