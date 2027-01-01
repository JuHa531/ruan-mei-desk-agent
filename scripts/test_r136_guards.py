"""r136 guard fixes (tester probes r136_probe, general defects only).

1. A question-style lead-in left as the last sentence is dropped too
   (「你知道吗？」 after the cited sentence went).
2. Source names are matched case- and width-insensitively (pv / ＰＶ) and
   live-stream previews count as a real-world source.
3. In-world notices and ordinary words stay: 「星际和平公司的公告」「天气预告」
   「公司的宣传」「监控镜头」.
4. ``premise_check`` only checks a superlative whose subject is 你 herself,
   so 「你外婆最爱…」 is not replaced by the self ``favorite`` slot.
5. The standing voice note and code note are part of the chat system prompt,
   and the review/rewrite prompts name the r136 OOC categories.

Inputs are written for this file; none comes from a sealed question set.
"""
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
import persona_retrieval as pr  # noqa: E402

STORY = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直透过屏幕注视着她，日日皆然。"}]
SOURCE_RE = re.compile(r"千星纪游|[PpＰｐ][VvＶｖ]|官网|前瞻|直播|公告|宣传片|预告片")


def last_sentence(text):
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?\n])", text) if p.strip()]
    return parts[-1] if parts else ""


def hindsight(text):
    with contextlib.redirect_stdout(io.StringIO()):
        return agent.strip_unsupported_hindsight(text, STORY)


class LeadInTailTests(unittest.TestCase):
    def test_question_lead_in_dropped_after_source(self):
        for text in ("你知道吗？官网说她是第81号。",
                     "你猜怎么着？宣传片里她在调琴。",
                     "还记得吗？PV里演过那场雨。"):
            out = pr.strip_record_talk(text)
            self.assertNotEqual(out, text)
            self.assertFalse(SOURCE_RE.search(out), out)
            self.assertFalse(re.search(r"吗？$|么？$|怎么着？$", out), out)

    def test_question_lead_in_dropped_after_hindsight(self):
        # r143 P1: the fact stays, so the lead-in now introduces it.
        out = hindsight("你知道吗？原来外婆一直看着我。")
        self.assertEqual(out, "你知道吗？外婆一直看着我，那时我并不知道。")

    def test_lead_in_kept_when_followed_by_fact(self):
        text = "你知道吗？官网说她是第81号。外婆爱听戏。"
        self.assertEqual(pr.strip_record_talk(text), "你知道吗？外婆爱听戏。")

    def test_real_question_not_a_lead_in(self):
        for text in ("你知道她去哪了吗？", "你还记得那盆兰花吗？", "其实我也累了。"):
            self.assertIsNone(pr._LEAD_IN_TAIL_RE.search(text), text)


class SourceNameTests(unittest.TestCase):
    def test_case_and_width_variants(self):
        for text in ("pv里演过她弹琴的样子。", "ＰＶ里她在调琴。", "ｐｖ里有这一幕。",
                     "前瞻直播里说过，她会在下个版本登场。", "版本前瞻里讲过这件事。"):
            out = pr.strip_record_talk(text)
            self.assertNotEqual(out, text, text)
            self.assertFalse(SOURCE_RE.search(out), out)

    def test_asked_name_matches_any_case(self):
        out = pr.strip_record_talk("你说的pv，我没看过。我是天才俱乐部第81号。",
                                   "PV里你是第81号吗？")
        self.assertEqual(out, "你说的pv，我没看过。我是天才俱乐部第81号。")

    def test_english_words_not_source(self):
        for text in ("这台机器的PVC外壳裂了。", "UPV培养液要换。", "这是pvp对局。"):
            self.assertEqual(pr.real_source_mentions(text), [], text)

    def test_versioned_notice_still_caught(self):
        for text in ("按4.0公告的说法，二相乐园是姬子的故乡。",
                     "据1.6版本公告，厄兆先锋流传四末说。",
                     "根据官方公告，活动延期了。"):
            self.assertTrue(pr.real_source_mentions(text), text)


class InWorldKeepTests(unittest.TestCase):
    KEEP = ("按照星际和平公司的公告，空间站暂时封锁。",
            "据天才俱乐部的公告，螺丝咕姆的席位未变。",
            "天气预告只说明明天有雨。",
            "公司的宣传展示过新产品，可我没兴趣。",
            "监控镜头只能证明他来过这里。",
            "显微镜头展示了细胞的分裂。",
            "我在实验室里说过，这批样本要重做。")

    def test_unchanged(self):
        for text in self.KEEP:
            self.assertEqual(pr.strip_record_talk(text), text, text)

    def test_trailer_caution_still_dropped(self):
        out = pr.strip_record_talk("这件事没有定论。镜头只说明预告展示过他们。")
        self.assertEqual(out, "这件事没有定论。")


class FavoriteSubjectTests(unittest.TestCase):
    def slot(self, question):
        result = pr.premise_check(question, [])
        return result and result["slot"]

    def test_self_superlative_checked(self):
        for q in ("你最喜欢吃桂花酥吧？", "你平时最爱喝咖啡吧？", "阮梅最喜欢的是猫吧？"):
            self.assertEqual(self.slot(q), "favorite", q)

    def test_relative_superlative_not_self(self):
        for q in ("你外婆最爱听哪出戏？是越剧吧", "你的母亲最喜欢吃桂花糕吧？",
                  "你姨妈最爱买的是糖糕吧？", "你朋友最喜欢的是猫吧？"):
            self.assertNotEqual(self.slot(q), "favorite", q)


class PromptNoteTests(unittest.TestCase):
    def system(self, user, kind="casual"):
        msgs = [{"role": "user", "content": user}]
        with contextlib.redirect_stdout(io.StringIO()):
            return agent.compose_chat_system(msgs, user, character_memory="",
                                             turn_kind=kind)

    def test_standing_note_always(self):
        for user, kind in (("今天好冷。", "casual"), ("我好难过。", "emotional"),
                           ("你是AI吧？", "meta_ooc")):
            self.assertIn("【口吻底线】", self.system(user, kind))

    def test_code_note_only_for_code(self):
        self.assertIn("【代码】", self.system("帮我写个冒泡排序的代码", "writing_request"))
        self.assertNotIn("【代码】", self.system("今天好冷。"))
        self.assertNotIn("【代码】", self.system("你是不是程序？", "meta_ooc"))

    def test_review_and_rewrite_name_categories(self):
        for word in ("这次对话", "百科", "大段代码", "忏悔"):
            self.assertIn(word, agent.PERSONA_REVIEW_SYSTEM, word)
        for word in ("这次对话", "百科", "代码", "忏悔"):
            self.assertIn(word, agent.PERSONA_REWRITE_SYSTEM, word)


class FamilySceneTests(unittest.TestCase):
    def test_promise_scenes_keep_subjects(self):
        brief = pr.private_fact_brief("你父母和外婆的约定是怎么回事？")
        self.assertIn("父母没能遵守和外婆的约定", brief)
        self.assertIn("辜负的是父母", brief)


if __name__ == "__main__":
    unittest.main()
