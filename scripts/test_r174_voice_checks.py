"""r174：说话层通用检查补充（占位符「××」、知道/不知道的极性、诊断文本日志、草稿提示）。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import voice_stage as vs  # noqa: E402


class PlaceholderTest(unittest.TestCase):
    def test_cross_placeholder(self):
        self.assertIn("placeholder", vs.problems("帮我写封请假信", "可以这样写。",
                                                 "致××：我因身体不适，需请假一天。"))

    def test_bare_xx(self):
        self.assertIn("placeholder", vs.problems("写个开头", "开头先问好。", "XX经理，您好。"))

    def test_question_placeholder_exempt(self):
        self.assertNotIn("placeholder", vs.problems("××是什么意思？", "××常用来代替不便写出的字。",
                                                    "××只是替代不便写出的字。"))

    def test_normal_text(self):
        self.assertFalse(vs._PLACEHOLDER_RE.search("我觉得这个函数写得很干净，x 和 y 各算一次。"))


class KnowingPolarityTest(unittest.TestCase):
    def test_unknowing_turned_knowing(self):
        codes = vs.problems("你知道她一直在看着你吗？", "我当时不曾知晓她在注视着我。",
                            "这一点我很清楚，她一直在注视着我。")
        self.assertIn("polarity:knowing", codes)
        self.assertIn("不知道", vs.retry_note(codes))

    def test_unknowing_kept(self):
        codes = vs.problems("你知道她一直在看着你吗？", "我当时不曾知晓她在注视着我。",
                            "那时我并不知道，她一直在注视着我。")
        self.assertNotIn("polarity:knowing", codes)

    def test_draft_knowing_no_flag(self):
        codes = vs.problems("你知道这件事吗？", "我知道这件事。", "这件事我很清楚。")
        self.assertNotIn("polarity:knowing", codes)


class PronounTest(unittest.TestCase):
    def test_female_name_with_he(self):
        codes = vs.problems("黑塔是第几号？", "黑塔是第83号会员，我是第81号。",
                            "黑塔是第83号。我是第81号。这座空间站是他的。")
        self.assertIn("pronoun:黑塔", codes)
        self.assertIn("代词", vs.retry_note(codes))

    def test_correct_pronoun(self):
        self.assertEqual(vs.pronoun_mismatch("黑塔是第83号，她的空间站很热闹。"), [])
        self.assertEqual(vs.pronoun_mismatch("景元是罗浮的将军，他很从容。"), [])

    def test_other_name_resets_window(self):
        self.assertEqual(vs.pronoun_mismatch("黑塔请来了景元，他答应了。"), [])

    def test_male_name_with_she(self):
        self.assertEqual(vs.pronoun_mismatch("阿兰负责安保，她很尽职。"), ["阿兰"])

    def test_far_sentence_ignored(self):
        self.assertEqual(vs.pronoun_mismatch("黑塔很忙。一。二。三。他来了。"), [])

    def test_compounds_ignored(self):
        self.assertEqual(vs.pronoun_mismatch("黑塔和其他人谈过，他们都同意。"), [])

    def test_draft_already_wrong_not_flagged(self):
        codes = vs.problems("q", "黑塔说他很忙。", "黑塔说他很忙。")
        self.assertFalse([c for c in codes if c.startswith("pronoun")])


class TextLogTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.pop("MEIMEI_VOICE_TEXT_LOG", None)

    def tearDown(self):
        os.environ.pop("MEIMEI_VOICE_TEXT_LOG", None)
        if self._env is not None:
            os.environ["MEIMEI_VOICE_TEXT_LOG"] = self._env

    def _run(self, cfg, replies, latency=True):
        it = iter(replies)
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(cfg, text_log_path=str(Path(d) / "t.jsonl"))
            lat = str(Path(d) / "l.jsonl") if latency else False
            text, info = vs.speak("你好吗？", "我很好。", cfg=cfg, generate=lambda m: next(it),
                                  log=lambda *a: None, latency_log=lat)
            p = Path(cfg["text_log_path"])
            rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return text, info, rows

    def test_off_by_default(self):
        _, _, rows = self._run({"model": "m"}, ["我很好。"])
        self.assertEqual(rows, [])

    def test_config_on_records_draft_and_replies(self):
        text, info, rows = self._run({"model": "m", "log_text": True}, ["××很好。", "我很好。"])
        self.assertEqual(text, "我很好。")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["draft"], "我很好。")
        self.assertEqual([a["reply"] for a in rows[0]["attempts"]], ["××很好。", "我很好。"])
        self.assertIn("placeholder", rows[0]["attempts"][0]["problems"])
        self.assertEqual(rows[0]["used"], "local")

    def test_env_on_and_fallback(self):
        os.environ["MEIMEI_VOICE_TEXT_LOG"] = "1"
        text, info, rows = self._run({"model": "m", "max_attempts": 2}, ["××", "××"])
        self.assertEqual(text, "我很好。")
        self.assertEqual(rows[0]["used"], "draft")

    def test_env_off_overrides_config(self):
        os.environ["MEIMEI_VOICE_TEXT_LOG"] = "0"
        _, _, rows = self._run({"model": "m", "log_text": True}, ["我很好。"])
        self.assertEqual(rows, [])

    def test_no_log_without_latency_flag(self):
        _, _, rows = self._run({"model": "m", "log_text": True}, ["我很好。"], latency=False)
        self.assertEqual(rows, [])


class AnchorNoteTest(unittest.TestCase):
    def test_only_starred_lines(self):
        import family_anchor as fa
        note = fa.plain_anchor_note(["外婆满头银发。"], story=["外婆满头银发。", "如今我照料蕨类。"])
        self.assertIn("回答只用 ★ 原句", note)
        self.assertIn("★ ", note)
        self.assertNotIn("[S", note)


class DraftPromptTest(unittest.TestCase):
    def test_practical_rule(self):
        p = vs.DRAFT_PROMPT
        # r187: the opening view is a plain first sentence, no 「态度：」 field
        # and no 「我认为」-style lead-in formula
        self.assertNotIn("以「我」开头", p)
        self.assertIn("实用请求（写代码、科普、攻略、求职、学习方法）先用一句说她对这件事本身的看法", p)
        self.assertIn("200字", p)
        self.assertNotIn("[S", p)


if __name__ == "__main__":
    unittest.main()
