"""12-15 新架构：DS 草稿 + 本地模型说话（app/voice_stage.py）。

只测通用检查（专名、编号、肯定否定、来源泄漏、占位符、客服收尾、英文）、
重说与回退草稿的流程，以及 app 的接线开关。所有例句都是为本测试新写的，
不取自封存题、答卷或往届失败题。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import voice_stage as vs  # noqa: E402

KNOWN = ["天才俱乐部", "黑塔", "螺丝咕姆", "空间站「黑塔」", "星穹列车"]
CARDS = [{"id": "t1", "title": "天才俱乐部",
          "text": "天才俱乐部的第81号会员是阮·梅，第76号会员是螺丝咕姆。"}]


def quiet(*_a, **_k):
    pass


class ProblemTests(unittest.TestCase):
    def test_faithful_restyle_passes(self):
        draft = "不是。天才俱乐部的第81号会员是阮·梅，螺丝咕姆是第83号。"
        reply = "不是这样。我在天才俱乐部是第81号，螺丝咕姆排在第83号。"
        self.assertEqual(vs.problems("你是第83号会员吗？", draft, reply, "", KNOWN), [])

    def test_lost_noun_and_number(self):
        draft = "螺丝咕姆是天才俱乐部第83号会员。"
        codes = vs.problems("q", draft, "他是一位很有分寸的同僚，第83号。", "", KNOWN)
        self.assertIn("noun_lost:螺丝咕姆", codes)
        self.assertIn("noun_lost:天才俱乐部", codes)
        codes = vs.problems("q", draft, "螺丝咕姆是天才俱乐部的成员。", "", KNOWN)
        self.assertIn("number_lost:83", codes)

    def test_added_noun_and_number(self):
        draft = "螺丝咕姆是天才俱乐部的会员。"
        codes = vs.problems("q", draft, "螺丝咕姆是天才俱乐部第12号会员，常去黑塔那里。", "", KNOWN)
        self.assertIn("number_added:12", codes)
        self.assertIn("noun_added:黑塔", codes)

    def test_number_in_question_may_appear(self):
        codes = vs.problems("第83号是谁？", "是螺丝咕姆。", "第83号是螺丝咕姆。", "", KNOWN)
        self.assertEqual(codes, [])

    def test_polarity_flip(self):
        draft = "并非如此，那场实验没有失败。"
        self.assertIn("polarity", vs.problems("q", draft, "那场实验很成功，你说得对。", "", KNOWN))
        self.assertEqual(vs.problems("q", draft, "不，那场实验并没有失败。", "", KNOWN), [])

    def test_chinese_numerals_count_and_labels_ignored(self):
        draft = "我是天才俱乐部第81号会员。"
        self.assertEqual(vs.problems("q", draft, "我在天才俱乐部是第八十一号。", "", KNOWN), [])
        draft = "〔某次活动4.2〕那是一次庆典。"
        self.assertEqual(vs.problems("q", draft, "那是一次庆典。", "", KNOWN), [])
        self.assertIn("leak:label", vs.problems("q", draft, "〔4.2〕那是一次庆典。", "", KNOWN))

    def test_polarity_only_for_denial_openings(self):
        draft = "周末我通常待在家里，没有特别安排，偶尔散步。"
        self.assertEqual(vs.problems("q", draft, "多半在家，偶尔出门走走，散散步。", "", KNOWN), [])
        draft = "你记反了。那是第二章的标题，不是第一章。"
        self.assertIn("polarity", vs.problems("q", draft, "那是第二章的标题，第一章另说。", "", KNOWN))

    def test_generic_leaks(self):
        draft = "我在培育一种耐寒的蕨。"
        for reply, code in (("资料显示我在培育一种耐寒的蕨。", "leak"),
                            ("我在培育一种耐寒的蕨。希望对你有帮助。", "service"),
                            ("我在培育【此处填写】的蕨。", "placeholder"),
                            ("我在培育一种耐寒的蕨，very nice。", "english"),
                            ("作为AI，我在培育一种耐寒的蕨。", "leak")):
            codes = vs.problems("你在忙什么？", draft, reply, "", KNOWN)
            self.assertTrue(any(c.startswith(code) for c in codes), (reply, codes))

    def test_too_short_and_empty(self):
        draft = "这株蕨叶片背面有孢子囊群，需要保持湿润，避免直射，每隔三天浇一次水，冬季减少。"
        self.assertIn("too_short", vs.problems("q", draft, "要湿润。", "", KNOWN))
        self.assertEqual(vs.problems("q", draft, "", "", KNOWN), ["empty"])

    def test_quoted_title_must_survive(self):
        draft = "那次任务叫《温室里的回声》。"
        codes = vs.problems("q", draft, "那次任务名字很好听。", "", KNOWN)
        self.assertIn("noun_lost:温室里的回声", codes)

    def test_self_name_not_required(self):
        draft = "阮·梅是我。我在空间站「黑塔」做研究。"
        self.assertEqual(vs.problems("你是谁", draft, "是我。我在空间站「黑塔」做研究。", "", KNOWN), [])


class SpeakFlowTests(unittest.TestCase):
    def test_first_attempt_used(self):
        calls = []

        def gen(msgs):
            calls.append(msgs)
            return "阮·梅：嗯。螺丝咕姆是天才俱乐部第83号会员。"
        text, info = vs.speak("他是谁？", "螺丝咕姆是天才俱乐部第83号会员。", CARDS,
                              cfg=dict(vs.DEFAULT_CONFIG), known=KNOWN,
                              generate=gen, log=quiet)
        self.assertEqual(text, "嗯。螺丝咕姆是天才俱乐部第83号会员。")
        self.assertEqual(info["used"], "local")
        self.assertEqual(len(calls), 1)
        self.assertIn("【草稿】", calls[0][1]["content"])
        self.assertIn("【原文卡片】", calls[0][1]["content"])

    def test_retry_then_fallback_to_draft(self):
        replies = iter(["他是一位同僚。", "他是一位很好的同僚。"])
        seen = []

        def gen(msgs):
            seen.append(msgs)
            return next(replies)
        draft = "螺丝咕姆是天才俱乐部第83号会员。"
        text, info = vs.speak("他是谁？", draft, CARDS, cfg=dict(vs.DEFAULT_CONFIG),
                              known=KNOWN, generate=gen, log=quiet)
        self.assertEqual(text, draft)
        self.assertEqual(info["used"], "draft")
        self.assertEqual(len(info["attempts"]), 2)
        self.assertIn("螺丝咕姆", seen[1][-1]["content"])  # retry note names the noun

    def test_retry_succeeds(self):
        replies = iter(["他是同僚。", "我记得螺丝咕姆，他是天才俱乐部第83号会员。"])
        text, info = vs.speak("他是谁？", "螺丝咕姆是天才俱乐部第83号会员。", CARDS,
                              cfg=dict(vs.DEFAULT_CONFIG), known=KNOWN,
                              generate=lambda m: next(replies), log=quiet)
        self.assertEqual(info["used"], "local")
        self.assertTrue(text.startswith("我记得"))

    def test_model_down_keeps_draft(self):
        def gen(_m):
            raise OSError("connection refused")
        text, info = vs.speak("你好", "你来了。", None, cfg=dict(vs.DEFAULT_CONFIG),
                              known=KNOWN, generate=gen, log=quiet)
        self.assertEqual(text, "你来了。")
        self.assertEqual(len(info["attempts"]), 1)

    def test_latency_log_has_no_text(self):
        import json as _json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "lat.jsonl"
            vs.speak("秘密问题", "秘密草稿。", None, cfg=dict(vs.DEFAULT_CONFIG),
                     known=KNOWN, generate=lambda m: "秘密回答。", log=quiet,
                     latency_log=str(log_path))
            raw = log_path.read_text(encoding="utf-8")
            row = _json.loads(raw)
            self.assertEqual(row["used"], "local")
            self.assertIn("seconds", row)
            self.assertNotIn("秘密", raw)

    def test_prompt_format_with_history(self):
        hist = [{"role": "user", "content": "早。"}, {"role": "assistant", "content": "早。"}]
        msgs = vs.build_messages("今天做什么？", "照料蕨类。",
                                 vs.cards_text(CARDS), vs.history_block(hist))
        user = msgs[1]["content"]
        self.assertTrue(user.index("【前面的对话】") < user.index("【对方的话】")
                        < user.index("【草稿】") < user.index("【原文卡片】"))
        self.assertIn("对方：早。", user)

    def test_cards_text_capped(self):
        cards = [{"title": "长", "text": "字" * 5000}]
        self.assertLessEqual(len(vs.cards_text(cards, limit=300)), 300)


class WiringTests(unittest.TestCase):
    def test_active_only_for_cloud_persona_turns(self):
        import agent_server as agent
        on = {"enabled": True, "model": "x"}
        cloud = {"_model_profile": {"provider": "deepseek"}, "_voice_stage": on}
        local = {"_model_profile": {"provider": "local"}, "_voice_stage": on}
        self.assertTrue(agent.voice_stage_active(cloud, True))
        self.assertFalse(agent.voice_stage_active(cloud, False))   # computer task
        self.assertFalse(agent.voice_stage_active(local, True))    # offline path
        off = dict(cloud, _voice_stage={"enabled": False, "model": "x"})
        self.assertFalse(agent.voice_stage_active(off, True))

    def test_reply_restores_official_glyphs(self):
        import agent_server as agent
        from unittest.mock import patch
        cfg = {"_voice_stage": dict(vs.DEFAULT_CONFIG, model="x"), "ollama": ""}
        with patch.object(agent.voice_stage, "ollama_generate",
                          return_value="可以走「终末视界·飞跃开拓」提前体验。"), \
                patch.object(agent.voice_stage, "record_latency"):
            out = agent.voice_stage_reply(cfg, "怎么提前体验？",
                                          "可以通过「终末视界•飞跃开拓」提前体验。", [], [])
        self.assertIn("终末视界•飞跃开拓", out)

    def test_config_file_loads(self):
        cfg = vs.load_config()
        self.assertIn("model", cfg)
        self.assertGreaterEqual(int(cfg["max_attempts"]), 1)


class FilterTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import voice_data_filter as vf
        self.vf = vf

    def row(self, reply, draft="我在温室里照看蕨类。", cat="casual", q="你在做什么？"):
        return {"id": "x", "category": cat, "question": q, "draft": draft,
                "reply": reply, "card_block": ""}

    def test_clean_sample_passes(self):
        reasons, _ = self.vf.check(self.row("在温室，照看那几株蕨。"), KNOWN, [])
        self.assertEqual(reasons, [])

    def test_training_only_rules(self):
        for reply, code in (("好的，我在温室照看蕨类。", "mech_open"),
                            ("我在温室照看蕨类！", "exclaim"),
                            ("（轻笑）我在温室照看蕨类。", "stage"),
                            ("按设定，我在温室照看蕨类。", "oow"),
                            ("这次对话里，我在温室照看蕨类。", "meta")):
            reasons, _ = self.vf.check(self.row(reply), KNOWN, [])
            self.assertTrue(any(x.startswith(code) for x in reasons), (reply, reasons))

    def test_self_third_person_and_capability(self):
        reasons, _ = self.vf.check(self.row("阮·梅的编号是第81号。", draft="阮·梅的编号是第81号。"), KNOWN, [])
        self.assertIn("self_third", reasons)
        reasons, _ = self.vf.check(self.row("是她自己改的。", draft="是她自己改的。", cat="family"), KNOWN, [])
        self.assertIn("self_third", reasons)
        reasons, _ = self.vf.check(self.row("她当时很勇敢。", draft="她当时很勇敢。", cat="lore"), KNOWN, [])
        self.assertNotIn("self_third", reasons)
        reasons, _ = self.vf.check(self.row("叫我阮·梅就好。", draft="叫阮·梅就好。"), KNOWN, [])
        self.assertEqual(reasons, [])
        reasons, _ = self.vf.check(self.row("我这里没有窗，看不到天色。", draft="不清楚天气。"), KNOWN, [])
        self.assertIn("capability", reasons)

    def test_assistant_and_contradiction(self):
        reasons, _ = self.vf.check(self.row("你要查什么，说清楚，我来帮你。", draft="说清楚要查什么。"), KNOWN, [])
        self.assertIn("assistant", reasons)
        reasons, _ = self.vf.check(self.row("没有这回事。他教没教过我，我想不起。",
                                            draft="没有这回事。"), KNOWN, [])
        self.assertIn("contradict", reasons)

    def test_meta_draft_and_demo_copy(self):
        reasons, _ = self.vf.check(self.row("我是阮·梅。", draft="阮·梅不会讨论这类说法。"), KNOWN, [])
        self.assertIn("draft_meta", reasons)
        reasons, _ = self.vf.check(self.row("在温室，照看那几株蕨。"), KNOWN,
                                   ["在温室，照看那几株蕨。"])
        self.assertIn("demo_copy", reasons)

    def test_ungrounded_draft_name(self):
        row = self.row("黑塔是天才俱乐部会员。", draft="黑塔是天才俱乐部会员。",
                       cat="lore", q="她是谁？")
        row["card_block"] = "天才俱乐部会员众多。"
        reasons, _ = self.vf.check(row, KNOWN, [])
        self.assertTrue(any(x.startswith("draft_ungrounded") for x in reasons), reasons)

    def test_export_format_matches_runtime(self):
        row = self.row("在温室。")
        row["history"] = ""
        rec = self.vf.to_messages(row)
        self.assertEqual(rec["messages"][:2], vs.build_messages(
            row["question"], row["draft"], "", ""))
        self.assertEqual(rec["messages"][-1], {"role": "assistant", "content": "在温室。"})
        self.assertEqual(rec["meta"]["author"], "deepseek")


if __name__ == "__main__":
    unittest.main()
