"""r135 guards: whole-sentence deletion for real-source talk and denied hindsight.

r125-r134 patched clause surgery one phrasing at a time and each round's
probes found new fragments.  These tests check four invariants instead of a
preferred wording:

1. no unasked real-world source name in the output;
2. no sentence opens with a dangling particle left by a cut;
3. the last sentence is not a lead-in (「有件事我后来才明白。」);
4. the output is non-empty and is not the offending original.

Counter-examples must come back unchanged.  Inputs are the r132/r133/r134
probe sentences plus new ones written for this file; none comes from a sealed
question set.
"""
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
import persona_retrieval as pr  # noqa: E402

SOURCE_WORDS = ("官网", "官方网站", "官方介绍", "官方设定", "官方说法", "公告", "PV",
                "宣传", "预告", "千星纪游", "剧情文本", "主线剧情", "游戏剧情",
                "游戏里的剧情")
DANGLING_RE = re.compile(r"^(?:过|了|也|提|演|讲|写|说|按|照|里|中)")
LEAD_IN_RE = pr._LEAD_IN_TAIL_RE
STORY = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直透过屏幕注视着她，日日皆然。"}]
STORY_SHORT = [{"text": "外婆隔着屏幕看着她练习，少女不曾知晓。"}]
HINDSIGHT_WORDS = ("看着", "目光", "守着", "注视", "视线", "从未离开")
HINDSIGHT_LEADS = ("后来", "才明白", "才知道", "才发觉", "很晚", "原来", "想来", "回头", "就知道", "有件事")


def sentences(text):
    return [part.strip() for part in re.split(r"(?<=[。！？!?\n])", text) if part.strip()]


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


class InvariantMixin:
    def assert_invariants(self, original, got, banned=SOURCE_WORDS):
        self.assertTrue(re.sub(r"[\W_]+", "", got), (original, got))
        self.assertNotEqual(got, original)
        for word in banned:
            self.assertNotIn(word, got, (original, got))
        parts = sentences(got)
        for part in parts:
            self.assertIsNone(DANGLING_RE.match(part), (original, got))
        if got != pr.NEUTRAL_FALLBACK:
            self.assertIsNone(LEAD_IN_RE.search(parts[-1]), (original, got))


SOURCE_CHANGE = [
    # r132 probes
    "官方网站介绍过，我是天才俱乐部第81号。",
    "按版本公告的说法，差分宇宙由螺丝咕姆主导。",
    "PV里讲过四末说。",
    "在官方介绍中，黑塔是第83号。",
    "根据官网的介绍，我是天才俱乐部第81号。",
    "官网上提到过，我研究生命科学。",
    "从宣传视频来看，我喜欢戏曲。",
    "版本公告里写着：模拟宇宙由黑塔主导。",
    "官方设定中我擅长糕点。",
    "据千星纪游所记，厄兆先锋流传四末说。",
    "我喜欢戏曲，这一点官网也提过。",
    "正如PV中展示的那样，我在空间站做研究。",
    "官方说法是，我出身于嘉阳。",
    "游戏里的剧情告诉你，我在空间站。",
    "「四末说」是千星纪游记下厄兆先锋流传的一则预言。",
    # r133 probes
    "如官网所说，我是第81号。",
    "就像宣传片里那样，我常在实验室。",
    "官网写的是我生于嘉阳。",
    "在游戏剧情中，我和黑塔是同事。",
    "官方设定上她比我年长。",
    "按照PV的描述，那是一场实验。",
    "宣传片里展示过的那只猫，是我养的。",
    "我和黑塔共事，这在主线剧情里也交代过。",
    "剧情文本说我爱下棋。",
    # r134 probes
    "宣传片里也演过，我在空间站种过一株花。",
    "照公告的讲法，模拟宇宙归黑塔管。",
    "官网是这么写的：我是天才俱乐部第81号。",
    "拿官方介绍来说，我偏爱戏曲。",
    "剧情文本里提过，我和黑塔共事。",
    "这些在1.6版本公告中都有写到。",
    "就像宣传视频里那样，我在做研究。",
    "官网说她是第81号。",
    # r135 new
    "依公告所言，螺丝咕姆是第76号。",
    "我研究生命。PV里也演过这一段，你大概看过。",
    "我在空间站。说起来，官网介绍里也提到过这件事：",
    "预告片中出现过那株花，我种的。",
    "你想听的话，我可以讲。官方说明里写得很清楚，我是第81号。\n\n别的就不多说了。",
]

SOURCE_KEEP = [
    "空间站的公告说今天停电。",
    "过去的事不必再提。",
    "上次你说想看戏，我记着。",
    "中午记得吃些东西。",
    "在里面等我片刻。",
    "黑塔的说法未必可信。",
    "我的介绍就到这里，你还想知道什么？",
    "这份说明写得太粗糙了。",
    "星际和平公司的公告里写着禁运令。",
    "像黑塔说的那样，人偶会说话。",
    "这出戏的剧情很简单。",
    "以太战线是一种游戏，游戏里的规则很简单。",
    "是的，我在。",
    "那样也好。",
    "如你所说，点心要趁热。",
    "黑塔说过的话，我记得。",
    "剧团的公告今天贴出来了。",
    "你说得对，介绍过的东西就不必再讲了。",
    # r135 new
    "有件事我后来才明白：培养皿要先回温。",
    "我后来才明白。",
]


class SourceSentenceTest(InvariantMixin, unittest.TestCase):
    def test_source_sentences_meet_invariants(self):
        for text in SOURCE_CHANGE:
            with self.subTest(text=text):
                self.assert_invariants(text, pr.strip_record_talk(text))

    def test_counter_examples_unchanged(self):
        for text in SOURCE_KEEP:
            with self.subTest(text=text):
                self.assertEqual(pr.strip_record_talk(text), text)

    def test_other_sentences_survive(self):
        got = pr.strip_record_talk("我是天才俱乐部第81号。PV里讲过四末说。我喜欢戏曲。")
        self.assertEqual(got, "我是天才俱乐部第81号。我喜欢戏曲。")

    def test_whole_source_clause_keeps_fact(self):
        # r52 K35: the attribution goes, the fact in its own clause stays.
        cases = {
            "按4.0公告的说法，二相乐园是姬子的故乡。": "二相乐园是姬子的故乡。",
            "黑塔是第83号，官网也这么写，螺丝咕姆是第76号。": "黑塔是第83号，螺丝咕姆是第76号。",
            "我是第81号；据官方说明，黑塔是第83号。": "我是第81号；黑塔是第83号。",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(pr.strip_record_talk(text), expected)

    def test_clause_leaning_on_dropped_one_takes_sentence(self):
        for text in ("我研究生命，PV里也演过这一段，你大概看过。",
                     "（轻笑）官网说的那些，你也信？",
                     "宣传片里那株花，就是我培育的。"):
            with self.subTest(text=text):
                self.assertEqual(pr.strip_record_talk(text), pr.NEUTRAL_FALLBACK)

    def test_paragraphs_survive(self):
        got = pr.strip_record_talk("我在空间站。\n\n官网说我爱下棋。\n\n我喜欢戏曲。")
        self.assertEqual(got, "我在空间站。\n\n我喜欢戏曲。")

    def test_lead_in_left_at_end_is_dropped(self):
        got = pr.strip_record_talk("我喜欢戏曲。说来你可能不信：官网说我爱下棋。")
        self.assertEqual(got, "我喜欢戏曲。")

    def test_whole_reply_becomes_fixed_line(self):
        self.assertEqual(pr.strip_record_talk("PV里讲过四末说。"), pr.NEUTRAL_FALLBACK)
        for word in ("记录", "资料", "官网", "PV"):
            self.assertNotIn(word, pr.NEUTRAL_FALLBACK)

    def test_asked_source_may_be_referred_to(self):
        question = "官网上说你是第81号吗？"
        kept = "你说的官网我没看过，不过我确实是第81号。"
        self.assertEqual(pr.strip_record_talk(kept, question), kept)

    def test_asked_source_is_not_her_citation(self):
        # r135 planning 2(d): 「官网说X」 stays out-of-world even when asked.
        question = "官网上说你是第81号吗？"
        got = pr.strip_record_talk("是的。官网说她是第81号。", question)
        self.assertEqual(got, "是的。")


# r143 P1 (L18 ruling): the watched fact is true; a change restates only the
# knowing (「后来才明白」→「那时我并不知道」).  Plain facts moved to KEEP.
HINDSIGHT_CHANGE = [
    (STORY, "有件事我后来才明白。无论过了多久，她的目光一直透过屏幕落在我身上，日日如此。"),
    (STORY, "等我长大，才发觉外婆日日守着那块屏幕看我。"),
    (STORY, "外婆一直在看着我，这件事我很晚才知道。"),
    (STORY, "那时我就知道外婆在屏幕那头看着我。"),
    (STORY, "我常对着屏幕练戏。回头再看，她一直在看着我。"),
    (STORY, "外婆爱听戏。我后来才明白一件事：外婆一直看着我。"),
    (STORY, "外婆爱听戏。有件事我后来才明白。外婆一直看着我。"),
    (STORY_SHORT, "我每天对着屏幕练戏。后来才明白，外婆一直在看着我。"),
    (STORY_SHORT, "我每天对着屏幕练戏。直到很久以后我才知道，外婆一直看着我。"),
    (STORY_SHORT, "我每天对着屏幕练戏。原来外婆一直在屏幕那头看着我。"),
    (STORY_SHORT, "我每天对着屏幕练戏。多年后我才懂得，那道目光从未离开。"),
    (STORY_SHORT, "我每天对着屏幕练戏。如今想来，外婆一直看着我。"),
]

HINDSIGHT_KEEP = [
    (STORY, "说来你可能不信：外婆每天都隔着屏幕看着我。"),
    (STORY, "我那时不懂，外婆的目光从未离开过我。"),
    (STORY, "外婆一直看着我。"),
    (STORY, "她日日守着屏幕看我。"),
    (STORY, "我常对着屏幕练戏。可我从来不知，外婆每一天都在注视着我。"),
    (STORY, "我常对着屏幕练戏。外婆的视线，始终在那头。"),
    (STORY_SHORT, "我每天对着屏幕练戏。那时我还不知道，外婆始终守在屏幕后面。"),
    (STORY, "外婆其实一直隔着屏幕看着我，那时的我并不知道。"),
    (STORY, "外婆喜欢听戏，我每天唱给她听。"),
    (STORY, "我一直看着屏幕那头的外婆。"),
    (STORY, "外婆的目光很温和。"),
    (STORY, "我始终没能再回去看她。"),
    (STORY, "我一直看着屏幕练戏。"),
    (STORY, "外婆看着我长大。"),
    (STORY, "外婆其实很严厉。"),
    (STORY_SHORT, "我每天对着屏幕练戏，外婆很喜欢听。"),
    (STORY_SHORT, "那时我并不知道这些，只是练。"),
    (STORY_SHORT, "后来我离开了家乡，去了空间站。"),
    (STORY_SHORT, "现在才明白这个问题的答案并不简单。"),
]


class HindsightSentenceTest(InvariantMixin, unittest.TestCase):
    def test_denied_fact_sentences_meet_invariants(self):
        for cards, text in HINDSIGHT_CHANGE:
            with self.subTest(text=text):
                got = quiet(agent.strip_unsupported_hindsight, text, cards)
                self.assert_invariants(text, got, banned=HINDSIGHT_LEADS)
                self.assertIn("那时我并不知道", got)

    def test_counter_examples_unchanged(self):
        for cards, text in HINDSIGHT_KEEP:
            with self.subTest(text=text):
                self.assertEqual(quiet(agent.strip_unsupported_hindsight, text, cards), text)

    def test_single_sentence_is_not_returned_verbatim(self):
        got = quiet(agent.strip_unsupported_hindsight, "后来才明白，外婆一直看着我。", STORY)
        self.assertEqual(got, "外婆一直看着我，那时我并不知道。")

    def test_no_card_denial_no_change(self):
        text = "外婆一直看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, [{"text": "外婆爱听戏。"}]), text)

    def test_detector_lists_sentences(self):
        hits = agent.denied_fact_sentences("外婆爱听戏。外婆一直看着我。原来外婆一直看着我。", STORY)
        self.assertEqual(hits, ["原来外婆一直看着我。"])


class FinalInvariantsTest(InvariantMixin, unittest.TestCase):
    def test_final_invariants_drop_source_sentence(self):
        text = "我是天才俱乐部第81号。官网写的是我生于嘉阳。"
        got = quiet(agent.final_invariants, text, "你是第几号？", [], [], True, "lore")
        self.assertIn("第81号", got)
        self.assertNotIn("官网", got)

    def test_final_invariants_drop_hindsight(self):
        text = "我常对着屏幕练戏。有件事我后来才明白：外婆一直看着我。"
        got = quiet(agent.final_invariants, text, "说说你小时候", [], STORY, True, "casual")
        self.assertIn("练戏", got)
        self.assertIn("外婆一直看着我", got)
        for word in HINDSIGHT_LEADS:
            self.assertNotIn(word, got)


CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}


def reviewer(rewrite):
    calls = []

    def fake(cfg, payload, timeout=60):
        calls.append(payload)
        if "角色一致性审校员" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake, calls


def rewrites(calls):
    return [call for call in calls if call.get("_call_type") == "rewrite"]


class CloudRewriteTest(unittest.TestCase):
    def run_review(self, answer, rewrite, question, cards=None, kind="casual"):
        fake, calls = reviewer(rewrite)
        with patch.object(agent, "model_chat", fake):
            got = quiet(agent.apply_persona_review, CFG, question, answer,
                        history=[], turn_kind=kind, cards=cards)
        return got, calls

    def test_source_hit_sends_rewrite_with_note(self):
        got, calls = self.run_review("我喜欢戏曲，这一点官网也提过。", "我喜欢戏曲。",
                                     "你平时喜欢什么？")
        sent = rewrites(calls)
        self.assertEqual(len(sent), 1)
        self.assertIn("官网", sent[0]["messages"][1]["content"])
        self.assertIn("她自己的口吻", sent[0]["messages"][1]["content"])
        self.assertEqual(got, "我喜欢戏曲。")

    def test_hindsight_hit_sends_rewrite_with_note(self):
        _, calls = self.run_review("我常对着屏幕练戏。原来外婆一直看着我。", "我常对着屏幕练戏。",
                                   "你小时候练戏吗？", cards=STORY)
        sent = rewrites(calls)
        self.assertEqual(len(sent), 1)
        self.assertIn("不曾知晓", sent[0]["messages"][1]["content"])

    def test_rewrite_still_citing_falls_to_sentence_drop(self):
        answer = "我喜欢戏曲，这一点官网也提过。"
        got, calls = self.run_review(answer, "我喜欢戏曲。官网也提过这一点。",
                                     "你平时喜欢什么？")
        self.assertEqual(len(rewrites(calls)), 1)
        final = quiet(agent.final_invariants, got, "你平时喜欢什么？", [], [], True, "casual")
        self.assertEqual(final, "我喜欢戏曲。")

    def test_clean_answer_sends_no_rewrite(self):
        _, calls = self.run_review("我喜欢戏曲。", "不应调用", "你平时喜欢什么？")
        self.assertEqual(rewrites(calls), [])


if __name__ == "__main__":
    unittest.main()
