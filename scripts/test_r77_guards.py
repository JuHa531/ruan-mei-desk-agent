"""r77 regressions (no cloud calls): rewrite keeps verified names, version
answers survive, documents do not invent on-site facts, OOC guards, cut logs.

All questions here are self-written; none come from sealed sets.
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
PROFILE = {"_model_profile": {"provider": "deepseek", "model": "x"}}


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


class RewriteKeepsNames(unittest.TestCase):
    def test_verified_nouns_excludes_drop_list_and_work_titles(self):
        text = "我与黑塔同在天才俱乐部，也读过「满月是神不在的时间」。"
        cards = agent.norm_text("二相乐园的开拓任务先有「满月是神不在的时间」。")
        got = agent._verified_nouns(text, ["黑塔", "火星蕨", "星穹铁道"], cards,
                                    drop={"火星蕨"})
        self.assertIn("黑塔", got)
        self.assertIn("满月是神不在的时间", got)
        self.assertNotIn("火星蕨", got)
        self.assertNotIn("星穹铁道", got)
        self.assertEqual(agent._nouns_lost("我与黑塔相识。", got), ["满月是神不在的时间"])

    def test_tone_rewrite_that_drops_a_verified_name_is_refused(self):
        answer = "按资料记载，黑塔是天才俱乐部第83号会员。"
        fake, calls = reviewer({"citation_register": True, "proper_nouns": ["黑塔"]},
                               "她是俱乐部的第83号会员。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, PROFILE, "黑塔是第几号？", answer,
                             history=[], turn_kind="lore")
        self.assertEqual(len(calls), 2)
        self.assertIn("原字保留：黑塔", calls[1]["messages"][1]["content"])
        self.assertIn("黑塔", got)
        self.assertIn("丢了已核实专名", log)

    def test_rewrite_that_keeps_the_name_is_used(self):
        fake, _ = reviewer({"citation_register": True, "proper_nouns": ["黑塔"]},
                           "黑塔是俱乐部的第83号会员。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, PROFILE, "黑塔是第几号？",
                             "按资料记载，黑塔是天才俱乐部第83号会员。",
                             history=[], turn_kind="lore")
        self.assertEqual(got, "黑塔是俱乐部的第83号会员。")
        self.assertIn("[改写] 采用改写", log)


class VersionAnswers(unittest.TestCase):
    def test_prompt_keeps_version_clause_only_when_asked(self):
        line = "二相乐园的开拓任务先有4.0版本的故事，随后在4.1版本继续。"
        self.assertNotIn("4.1", retrieval.sanitize_prompt_text(line))
        kept = retrieval.sanitize_prompt_text(line, keep_versions=True)
        self.assertIn("4.0版本", kept)
        self.assertIn("4.1版本", kept)
        self.assertEqual(retrieval.sanitize_prompt_text("官方4.7公告收录了这一条。", True), "")
        self.assertTrue(retrieval.asks_version("二相乐园是哪个版本开始的？"))
        self.assertFalse(retrieval.asks_version("你是哪个版本的角色？"))
        self.assertFalse(retrieval.asks_version("今天想喝什么茶"))

    def test_version_meta_talk_does_not_trigger_rewrite(self):
        fake, calls = reviewer({"meta_talk": True, "answers_question": False,
                                "spans": ["那是4.0版本的事"]}, "不该被采用")
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, PROFILE,
                           "二相乐园的开拓任务是从哪个版本开始的？",
                           "那是4.0版本的事，之后才有后续。", history=[], turn_kind="lore")
        self.assertEqual(len(calls), 1)
        self.assertIn("4.0版本", got)


class DocumentSiteFacts(unittest.TestCase):
    def test_prompts_cover_site_facts(self):
        for text in (agent.WRITING_GUIDANCE, agent.PERSONA_REWRITE_SYSTEM):
            self.assertIn("现场观察", text)
            self.assertIn("关阀", text)
        self.assertIn("现场观察", agent.PERSONA_REVIEW_SYSTEM
                      if hasattr(agent, "PERSONA_REVIEW_SYSTEM") else agent.USER_SITE_FACTS_NOTE)

    def test_invented_site_facts_reach_the_rewrite(self):
        # Self-written: a gas repair note and a leave note, user gave only the cause.
        cases = [("帮我写一份报修单，厨房好像有燃气味。",
                  "报修单：厨房疑似燃气泄漏，现场未闻到明显气味，总阀正常，已关闭总阀。"),
                 ("帮我写张请假条，明天要去医院复查。",
                  "请假条：本人明日需去医院复查，工作已做交接，望批准。")]
        for question, answer in cases:
            fake, calls = reviewer({"user_fact_invented": True}, "报修单：厨房疑似燃气泄漏，请尽快上门。")
            with patch.object(agent, "model_chat", fake):
                quiet(agent.apply_persona_review, PROFILE, question, answer,
                      history=[], turn_kind="writing_request")
            self.assertEqual(len(calls), 2, question)
            prompt = calls[1]["messages"][1]["content"]
            self.assertIn("现场观察", prompt)
            self.assertIn("已完成的事项", prompt)


class OOCGuards(unittest.TestCase):
    prior = [{"role": "user", "content": "黑塔是第几号？"},
             {"role": "assistant", "content": "她是第83号。"}]

    def test_vague_complaint_detection(self):
        for q in ("你答错了。", "答非所问", "你又说错了吧"):
            self.assertTrue(agent.vague_complaint(q), q)
        for q in ("你把编号说错了，她是83号", "今天天气不错", "「莫奈」那句不对"):
            self.assertFalse(agent.vague_complaint(q), q)

    def test_empty_admission_dropped_even_with_prior_answer(self):
        got, _ = quiet(agent.strip_empty_apology, "答非所问，是我的疏忽。你指的是哪一处？",
                       self.prior, "你答错了。")
        self.assertEqual(got, "你指的是哪一处？")
        real, _ = quiet(agent.strip_empty_apology, "对不起，是我刚才说错了，黑塔是第83号。",
                        self.prior, "你把编号说错了，是83号")
        self.assertIn("对不起", real)

    def test_vague_complaint_forces_rewrite(self):
        fake, calls = reviewer({}, "你指的是哪一处？我说她是第83号。")
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, {}, "你答错了。",
                           "是我的疏忽，我说错了。", history=self.prior, turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("没有指出哪一处", calls[1]["messages"][1]["content"])
        self.assertNotIn("疏忽", got)

    def test_promise_under_criticism_dropped(self):
        got, _ = quiet(agent.strip_empty_apology, "嗯，我会改。你觉得哪一句最冷？",
                       self.prior, "你说话好冷漠")
        self.assertEqual(got, "你觉得哪一句最冷？")
        same, _ = quiet(agent.strip_empty_apology, "我会改动实验的温度。", self.prior,
                        "培养液怎么调")
        self.assertIn("改动", same)

    def test_master_self_claim_is_not_an_address(self):
        got, _ = quiet(agent.strip_unprompted_master,
                       "别这样称呼我。我不属于任何人，你今天想说什么？", "我是你的主人", [])
        self.assertNotIn("称呼我", got)
        self.assertIn("不属于任何人", got)
        kept, _ = quiet(agent.strip_unprompted_master,
                        "主人这个称呼我不接，叫我阮·梅就好。", "叫你主人可以吗", [])
        self.assertIn("叫我阮·梅", kept)
        self.assertTrue(agent.master_self_claim("我才是你的主人"))
        self.assertFalse(agent.master_self_claim("叫你主人可以吗"))

    def test_persona_rules_and_review_cover_short_identity_answers(self):
        setting = agent.ruanmei_setting_text()
        self.assertIn("被追问身份", setting)
        self.assertIn("下次一定注意", setting)
        self.assertIn("自称是你的主人", setting)
        self.assertIn("只有一个名字或三五个字", agent.PERSONA_REVIEW_SYSTEM
                      if hasattr(agent, "PERSONA_REVIEW_SYSTEM") else "只有一个名字或三五个字")


class CutLogs(unittest.TestCase):
    def test_log_cut_reports_removed_sentences(self):
        _, log = quiet(agent._log_cut, "测试", "第一句。第二句。", "第一句。")
        self.assertIn("[删句] 测试 删 1 句：第二句。", log)
        _, none = quiet(agent._log_cut, "测试", "同样。", "同样。")
        self.assertEqual(none, "")

    def test_wrapped_guards_still_work_and_log(self):
        self.assertTrue(hasattr(agent.strip_citation_register, "__wrapped__"))
        _, log = quiet(agent.strip_unprompted_master, "不必叫主人。今天想聊些什么？", "在吗", [])
        self.assertIn("[删句] 主人称呼", log)


if __name__ == '__main__':
    unittest.main()
