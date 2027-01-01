"""r182 W1–W4：草稿用「态度：/内容：」两段写出她的态度，说话层按字面校验（stance_kept），
解析失败时退回旧的 stance_lost；字段名不得漏进回复；往事改用「我」叙述；「记不清」只限往事事件。
例句均为编写自拟，不取自任何封存卷，也不照往届失败题改写。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import voice_stage as vs  # noqa: E402


def quiet(*_a, **_k):
    pass


CFG = dict(vs.DEFAULT_CONFIG)
CFG["max_attempts"] = 2


class ParseDraftTest(unittest.TestCase):
    def test_structured_with_stance(self):
        p = vs.parse_draft("态度：我觉得先把问题拆小。\n内容：先写测试，再改代码。")
        self.assertTrue(p["structured"])
        self.assertEqual(p["stance"], "我觉得先把问题拆小。")
        self.assertEqual(p["content"], "先写测试，再改代码。")

    def test_stance_none(self):
        for raw in ("态度：无\n内容：不是，那是另一位会员。", "态度：（无）\n内容：不是。",
                    "态度：无。\n内容：不是。"):
            p = vs.parse_draft(raw)
            self.assertTrue(p["structured"], raw)
            self.assertEqual(p["stance"], "", raw)
            self.assertFalse(vs.flat_draft(raw).startswith("态度"))

    def test_markdown_labels_and_missing_period(self):
        p = vs.parse_draft("**态度：** 我更喜欢安静的地方\n**内容：** 实验室里很静。")
        self.assertEqual(p["stance"], "我更喜欢安静的地方。")
        self.assertEqual(p["content"], "实验室里很静。")

    def test_content_label_missing(self):
        p = vs.parse_draft("态度：我不做这件事。\n替别人签名是伪造。")
        self.assertEqual(p["stance"], "我不做这件事。")
        self.assertEqual(p["content"], "替别人签名是伪造。")

    def test_unstructured_falls_back(self):
        for raw in ("我觉得浇水宁少勿多。多肉怕涝。", "普通的一段话。"):
            p = vs.parse_draft(raw)
            self.assertFalse(p["structured"])
            self.assertEqual(p["content"], raw)

    def test_stray_content_label_stripped(self):
        p = vs.parse_draft("先说结论。\n内容：后面的正文。")
        self.assertFalse(p["structured"])
        self.assertNotIn("内容：", p["content"])

    def test_stance_repeated_in_content(self):
        p = vs.parse_draft("态度：我更喜欢安静。\n内容：我更喜欢安静。实验室很静。")
        self.assertEqual(p["stance"], "")
        self.assertTrue(p["stance_in_content"])
        self.assertEqual(vs.flat_draft("态度：我更喜欢安静。\n内容：我更喜欢安静。实验室很静。"),
                         "我更喜欢安静。实验室很静。")

    def test_flat_draft_puts_stance_first(self):
        self.assertEqual(vs.flat_draft("态度：我觉得这值得一试。\n内容：每天十分钟就够。"),
                         "我觉得这值得一试。每天十分钟就够。")


class StanceKeptTest(unittest.TestCase):
    S = "我觉得学一门乐器最难的是每天坚持。"

    def test_kept_with_rewording(self):
        self.assertTrue(vs.stance_kept(self.S, "我倒觉得，学乐器最难的是每天都坚持。先从十分钟开始。"))

    def test_dropped_to_content(self):
        self.assertFalse(vs.stance_kept(self.S, "先从每天十分钟开始。音阶练熟再练曲子。"))

    def test_partial_without_wo_fails(self):
        # loose wording needs her own 「我」 in the first two sentences
        self.assertFalse(vs.stance_kept(self.S, "乐器要练。先练十分钟音阶。"))

    def test_literal_without_wo_fails(self):
        # r184 W1: the near-verbatim exemption is withdrawn; her 「我」 must stay
        self.assertFalse(vs.stance_kept(self.S, "学乐器最难的是每天坚持。先练十分钟。"))

    def test_other_opinion_fails(self):
        self.assertFalse(vs.stance_kept(self.S, "我喜欢安静的曲子。先练十分钟。"))

    def test_stance_in_second_sentence_ok(self):
        self.assertTrue(vs.stance_kept(self.S, "嗯。我觉得学乐器最难的是每天坚持。"))

    def test_empty_stance_always_kept(self):
        self.assertTrue(vs.stance_kept("", "随便什么。"))


class ProblemsStanceTest(unittest.TestCase):
    D = "态度：我觉得早睡比熬夜补觉更要紧。\n内容：睡前一小时不看屏幕。"

    def _codes(self, reply, raw=None):
        raw = raw or self.D
        p = vs.parse_draft(raw)
        stance = p["stance"] if p["structured"] else None
        return vs.problems("怎么改掉熬夜", vs.flat_draft(raw), reply, stance=stance)

    def test_kept_passes(self):
        self.assertEqual(self._codes("我觉得早睡比熬夜后补觉更要紧。睡前一小时别看屏幕。"), [])

    def test_dropped_flagged_with_stance_text(self):
        codes = self._codes("睡前一小时不看屏幕。让眼睛先歇下来。")
        self.assertTrue(any(c.startswith("stance_lost:我觉得早睡") for c in codes), codes)

    def test_no_stance_skips_check(self):
        raw = "态度：无\n内容：不是，那颗星球叫另一个名字。"
        self.assertNotIn("stance_lost", "".join(self._codes("不是。那颗星球另有名字。", raw)))

    def test_unstructured_uses_old_check(self):
        raw = "我对极光这种现象挺感兴趣。它是带电粒子撞上高层大气发出的光。"
        codes = vs.problems("极光是什么", raw, "是带电粒子发光。撞上高层大气就亮了。", stance=None)
        self.assertIn("stance_lost", codes)

    def test_retry_note_quotes_stance(self):
        note = vs.retry_note(["stance_lost:我觉得早睡比熬夜补觉更要紧。"])
        self.assertIn("我觉得早睡比熬夜补觉更要紧", note)


class FieldLeakTest(unittest.TestCase):
    def test_label_in_reply_flagged(self):
        for reply in ("态度：我觉得这样好。\n内容：先睡。", "我觉得这样好。\n内容：先睡。"):
            codes = vs.problems("q", "我觉得这样好。先睡。", reply)
            self.assertTrue(any(c.startswith("leak:") for c in codes), (reply, codes))

    def test_word_in_sentence_not_flagged(self):
        codes = vs.problems("q", "我看重内容是否扎实。", "我看重内容是否扎实。")
        self.assertFalse(any(c.startswith("leak:") for c in codes), codes)


class SpeakStructuredTest(unittest.TestCase):
    D = "态度：我觉得养猫要先想清楚能不能陪它十几年。\n内容：猫的寿命大多在十几年。"

    def test_model_gets_flat_numbered_draft(self):
        seen = []

        def gen(msgs):
            seen.append(msgs[-1]["content"])
            return "我觉得养猫要先想清楚，能不能陪它十几年。它们大多能活十几年。"
        text, info = vs.speak("想养猫", self.D, cfg=CFG, generate=gen, log=quiet)
        self.assertEqual(info["used"], "local")
        self.assertTrue(info["structured"])
        self.assertNotIn("态度：", seen[0])
        self.assertNotIn("内容：", seen[0])
        self.assertIn("①我觉得养猫要先想清楚能不能陪它十几年。", seen[0])

    def test_dropped_stance_is_noted_not_retold(self):
        # r187: a lost stance is recorded only; no second ask.
        calls = []

        def gen(msgs):
            calls.append(1)
            return "猫大多能活十几年。"
        text, info = vs.speak("想养猫", self.D, cfg=CFG, generate=gen, log=quiet)
        self.assertEqual(info["used"], "local")
        self.assertEqual(len(calls), 1)
        self.assertEqual(info["attempts"][0]["problems"], [])
        self.assertEqual(info["attempts"][0]["notes"], ["stance_lost"])

    def test_dropped_stance_keeps_local(self):
        # r187：只缺态度、事实检查都过时，直接采用本地回复，不回退草稿。
        text, info = vs.speak("想养猫", self.D, cfg=CFG,
                              generate=lambda m: "猫大多能活十几年。", log=quiet)
        self.assertEqual(info["used"], "local")
        self.assertEqual(text, "猫大多能活十几年。")
        self.assertNotIn("态度", text)

    def test_model_down_returns_flat_draft(self):
        def gen(_m):
            raise OSError("down")
        text, info = vs.speak("想养猫", self.D, cfg=CFG, generate=gen, log=quiet)
        self.assertEqual(info["used"], "draft")
        self.assertFalse(text.startswith("态度"))

    def test_latency_row_has_no_stance_text(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lat.jsonl"
            vs.speak("想养猫", self.D, cfg=CFG, generate=lambda m: "猫大多能活十几年。",
                     log=quiet, latency_log=str(path))
            row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertTrue(row["structured"])
        self.assertTrue(row["has_stance"])
        self.assertNotIn("养猫", json.dumps(row, ensure_ascii=False))


class DraftPromptTest(unittest.TestCase):
    P = vs.DRAFT_PROMPT

    def test_no_format_fields(self):
        # r187: the drafter writes plain text; old 「态度：」 drafts still parse.
        self.assertIn("不写「态度：」「内容：」这类栏目", self.P)
        self.assertNotIn("态度：无", self.P)
        self.assertIn("不用「我认为」「我觉得」「我这样看」「我先说」这类套话开头", self.P)

    def test_narrator_clause_removed(self):
        self.assertNotIn("照旁白视角转述", self.P)
        self.assertIn("一律改用「我」来说", self.P)
        self.assertIn("那时我并不知道", self.P)

    def test_forget_only_for_events(self):
        self.assertIn("不用「记不清」回避", self.P)

    def test_item_count_not_increased(self):
        import re
        items = re.findall(r"(?:^|\n)(\d)\. ", self.P)
        # r188 P1: the shared core has 3 items; category blocks are not numbered.
        self.assertLessEqual(len(items), 8)

    def test_data_gen_flattens_drafts(self):
        src = (ROOT / "scripts" / "voice_data_gen.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("vs.flat_draft("), 2)


if __name__ == "__main__":
    unittest.main()
