"""r143 guards (planning r143 P1/P2; general defects only).

1. Denied hindsight: the card denies only that she *knew*.  A sentence that
   says she knew then / came to know later has its knowing lead restated as
   「那时我并不知道」; the watched fact itself is kept.  A plain fact, or a
   sentence that already says she did not know, is not touched.
2. The persona delete chain is followed by an integrity check: a lead-in or
   the neutral line left over, a last sentence hanging on a function word, or
   more than half removed together with card points goes to fallback
   (restore clean sentences -> one rewrite -> neutral line).

Inputs are written for this file; none comes from a sealed question set.
"""
import contextlib
import io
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

STORY = [{"text": "少女不曾知晓，无论过了多久，外婆的目光一直透过屏幕注视着她，日日皆然。"}]
NOT_KNOWING = "那时我并不知道"


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


def logged(func, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = func(*args, **kwargs)
    return result, buf.getvalue()


class HindsightRestateTest(unittest.TestCase):
    RESTATED = {
        "我每天练戏。后来我才知道，外婆的目光一直落在我身上。":
            "我每天练戏。外婆的目光一直落在我身上，那时我并不知道。",
        "直到离开家乡以后才明白，外婆始终在屏幕那头看着我。":
            "外婆始终在屏幕那头看着我，那时我并不知道。",
        "原来外婆每天都隔着屏幕注视着我。": "外婆每天都隔着屏幕注视着我，那时我并不知道。",
        "那时我就知道外婆在屏幕后面看着我。": "外婆在屏幕后面看着我，那时我并不知道。",
        "外婆的视线一直没有离开，这一点我很晚才明白。": "外婆的视线一直没有离开，那时我并不知道。",
        "现在想来，外婆一直守着屏幕。": "外婆一直守着屏幕，那时我并不知道。",
        "有件事我后来才明白。外婆的目光一直透过屏幕落在我身上。":
            "外婆的目光一直透过屏幕落在我身上，那时我并不知道。",
    }
    KEPT = (
        "外婆其实一直隔着屏幕看着我，那时的我并不知道。",
        "外婆的目光一直透过屏幕落在我身上。",
        "那时我并不知道，外婆一直在屏幕那头看着我。",
        "我从来不知，外婆每天都在注视着我。",
        "我一直看着屏幕那头的外婆。",
        "后来我离开了家乡。",
        "后来才明白，练戏要先练气息。",
    )

    def test_knowing_lead_restated(self):
        for text, want in self.RESTATED.items():
            with self.subTest(text=text):
                got = quiet(agent.strip_unsupported_hindsight, text, STORY)
                self.assertEqual(got, want)
                self.assertIn(NOT_KNOWING, got)

    def test_facts_and_unknowing_kept(self):
        for text in self.KEPT:
            with self.subTest(text=text):
                self.assertEqual(quiet(agent.strip_unsupported_hindsight, text, STORY), text)

    def test_no_denying_card_no_change(self):
        text = "后来才明白，外婆一直看着我。"
        self.assertEqual(agent.strip_unsupported_hindsight(text, [{"text": "外婆爱听戏。"}]), text)
        self.assertEqual(agent.strip_unsupported_hindsight(text), text)

    def test_log_tag(self):
        _, log = logged(agent.strip_unsupported_hindsight, "原来外婆一直看着我。", STORY)
        self.assertIn("[往事]", log)


class IntegrityProblemTest(unittest.TestCase):
    def test_residues_flagged(self):
        cases = (
            ("你听我说。官网说我喜欢戏曲。", "你听我说。"),
            ("你知道吗？官网说我喜欢戏曲。", pr.NEUTRAL_FALLBACK),
            ("这件事要从戏台说起，原因是外婆爱听戏。", "这件事要从戏台说起，原因是"),
            ("我那时并不晓得。外婆的目光一直透过屏幕注视着我，日日如此。", "我那时并不晓得。"),
        )
        for before, after in cases:
            with self.subTest(after=after):
                self.assertTrue(agent.reply_integrity_problem(before, after, STORY))

    def test_answers_not_flagged(self):
        cases = (
            ("我在。", "我在。"),
            ("这是母亲做的。官网也提过。", "这是母亲做的。"),
            ("我是天才俱乐部第81号。官网写着这个。", "我是天才俱乐部第81号。"),
            ("你要找的人在里面。是阮梅。", "你要找的人在里面。是阮梅。"),
        )
        for before, after in cases:
            with self.subTest(after=after):
                self.assertEqual(agent.reply_integrity_problem(before, after, []), "")


class EnsureIntegrityTest(unittest.TestCase):
    def test_clean_sentences_restored(self):
        before = "我那时并不晓得。外婆的目光一直透过屏幕注视着我。"
        got, log = logged(agent.ensure_reply_integrity, before, "我那时并不晓得。",
                          "说说你外婆", STORY, "casual")
        self.assertEqual(got, before)
        self.assertIn("[完整性] 回退", log)

    def test_rewrite_used_when_restore_fails(self):
        before = "你知道吗？官网说我喜欢戏曲。"
        after = quiet(agent._persona_delete_chain, before, "你喜欢什么？", [], "casual")
        got, log = logged(agent.ensure_reply_integrity, before, after, "你喜欢什么？", [],
                          "casual", lambda b, a, p: "我喜欢戏曲，闲下来会听几段。")
        self.assertEqual(got, "我喜欢戏曲，闲下来会听几段。")
        self.assertIn("[完整性] 改写", log)

    def test_rewrite_still_citing_rejected(self):
        before = "你知道吗？官网说我喜欢戏曲。"
        after = quiet(agent._persona_delete_chain, before, "你喜欢什么？", [], "casual")
        got = quiet(agent.ensure_reply_integrity, before, after, "你喜欢什么？", [],
                    "casual", lambda b, a, p: "官网说我喜欢戏曲。")
        self.assertEqual(got, pr.NEUTRAL_FALLBACK)

    def test_rewrite_error_falls_to_neutral(self):
        def broken(*_):
            raise RuntimeError("offline")
        got = quiet(agent.ensure_reply_integrity, "你听我说。官网说我喜欢戏曲。", "你听我说。",
                    "你喜欢什么？", [], "casual", broken)
        self.assertEqual(got, pr.NEUTRAL_FALLBACK)

    def test_dangling_end_not_kept(self):
        got = quiet(agent.ensure_reply_integrity, "原因是官网说的那样。", "原因是",
                    "为什么？", [], "casual", None)
        self.assertEqual(got, pr.NEUTRAL_FALLBACK)


class FinalInvariantsIntegrityTest(unittest.TestCase):
    def run_final(self, text, question, cards=None, kind="casual", rewrite=None):
        return logged(agent.final_invariants, text, question, [], cards or [], True, kind,
                      rewrite=rewrite)

    def test_r128_public_examples_keep_meaning(self):
        for text, question in (("你要找的人在里面。是阮梅。", "你要找谁？"),
                               ("和朋友。两个人。", "她身边还有谁？"),
                               ("这是母亲做的。是母亲。", "这是谁做的？")):
            with self.subTest(text=text):
                got, _ = self.run_final(text, question)
                self.assertEqual(got, text)

    def test_hindsight_keeps_fact_on_final_path(self):
        got, log = self.run_final("我常对着屏幕练戏。有件事我后来才明白：外婆一直看着我。",
                                  "说说你小时候", STORY)
        self.assertEqual(got, "我常对着屏幕练戏。外婆一直看着我，那时我并不知道。")
        self.assertNotIn("[完整性]", log)

    def test_source_lead_in_residue_rewritten(self):
        got, log = self.run_final("你听我说。官网说我喜欢戏曲。", "你喜欢什么？",
                                  rewrite=lambda b, a, p: "我喜欢戏曲。")
        self.assertEqual(got, "我喜欢戏曲。")
        self.assertIn("[完整性] 改写", log)

    def test_source_residue_without_rewrite_is_neutral(self):
        got, _ = self.run_final("你知道吗？宣传片里我在调琴。", "你平时做什么？")
        self.assertEqual(got, pr.NEUTRAL_FALLBACK)

    def test_clean_answer_never_calls_rewrite(self):
        calls = []
        got, log = self.run_final("我喜欢戏曲。", "你喜欢什么？",
                                  rewrite=lambda *a: calls.append(a) or "x")
        self.assertEqual(got, "我喜欢戏曲。")
        self.assertEqual(calls, [])
        self.assertNotIn("[完整性]", log)

    def test_writing_route_untouched(self):
        text = "你听我说。官网说我喜欢戏曲。"
        got, _ = self.run_final(text, "写一段话", kind="writing_request",
                                rewrite=lambda *a: "不该调用")
        self.assertNotIn("不该调用", got)


class IntegrityRewriterTest(unittest.TestCase):
    def test_local_profile_has_no_rewriter(self):
        cfg = {"_model_profile": {"provider": "local", "model": "ruanmei"}}
        self.assertIsNone(agent.integrity_rewriter(cfg, "你好", []))

    def test_cloud_rewriter_sends_one_rewrite_call(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            return {"message": {"content": "我喜欢戏曲。"}}
        cfg = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}
        rewrite = agent.integrity_rewriter(cfg, "你喜欢什么？", STORY)
        with patch.object(agent, "model_chat", fake):
            got = rewrite("你听我说。官网说我喜欢戏曲。", "你听我说。", "只剩引子")
        self.assertEqual(got, "我喜欢戏曲。")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["_call_type"], "rewrite")
        prompt = calls[0]["messages"][1]["content"]
        self.assertIn("只剩引子", prompt)
        self.assertIn("外婆的目光", prompt)


import json  # noqa: E402
import offdomain_voice as ov  # noqa: E402

PAD = ("它和周围的环境一起变化，温度、湿度和光照都会改变它的样子，时间久了差别就更明显，"
       "观察的时候要把条件写清楚，再隔几天对照一次，结果才说得清楚。")


class OpenerStanceTest(unittest.TestCase):
    """P3: any chat reply over STANCE_CHECK_PROSE has its opener checked."""
    ENTRY = ("潮汐主要由月球和太阳的引力共同作用形成。", "彩虹的成因在于阳光经过水滴时发生折射和反射。",
             "光合作用把二氧化碳和水转化成葡萄糖和氧气。", "地震源自地壳板块之间积累的应力突然释放。",
             "发酵过程中酵母把糖分解为酒精和二氧化碳。")
    STANCE = ("这件事说到底是耐心问题。", "我倒觉得潮汐比人们想的有意思。", "别急，先把手头的事放一放。",
              "彩虹不难懂，难的是等它出现。", "今天的风有点凉，记得加件衣服。")

    def test_entry_openers_flagged_without_category(self):
        for opener in self.ENTRY:
            with self.subTest(opener=opener):
                self.assertIn("no_stance", ov.lecture_defects(opener + PAD, ""))

    def test_stance_openers_pass(self):
        for opener in self.STANCE:
            with self.subTest(opener=opener):
                self.assertEqual(ov.lecture_defects(opener + PAD, ""), [])

    def test_short_reply_not_checked(self):
        self.assertEqual(ov.lecture_defects(self.ENTRY[0], ""), [])

    def test_writing_route_skips_long_check(self):
        self.assertEqual(ov.lecture_defects(self.ENTRY[0] + PAD, "", long_check=False), [])

    def test_exemplars_never_flagged(self):
        data = json.load(open(ov.EXEMPLAR_FILE, encoding="utf-8"))
        texts = []

        def walk(node):
            if isinstance(node, dict):
                for key in ("answer", "reply", "text"):
                    if isinstance(node.get(key), str):
                        texts.append(node[key])
                for value in node.values():
                    if isinstance(value, (dict, list)):
                        walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(data)
        self.assertGreaterEqual(len(texts), 14)
        for text in texts:
            with self.subTest(text=text[:20]):
                self.assertNotIn("no_stance", ov.lecture_defects(text, "", unclassified_chat=True))

    def test_stance_only_note_rewrites_first_sentence(self):
        note = ov.format_rewrite_note(["no_stance"])
        self.assertIn("只改第一句", note)
        self.assertIn("原样保留", note)
        self.assertNotIn("一百二十字", note)
        self.assertIn("一百二十字", ov.format_rewrite_note(["no_stance", "list"]))


class OwnPastCoverageTest(unittest.TestCase):
    """P4: own-past turns carry story cards and the coverage note."""
    QUESTIONS = (("你小时候怎么学戏的？", "casual"), ("你外婆是个什么样的人？", "casual"),
                 ("你的名字是怎么来的？", "lore"), ("你爸妈是做什么的？", "casual"),
                 ("你小时候在哪里长大？", "casual"), ("你还记得小时候第一次见到生命的样子吗？", "emotional"))

    def test_note_asks_for_all_related_points_in_order(self):
        self.assertIn("都要说到", agent.OWN_PAST_FOCUS_NOTE)
        self.assertIn("按时间先后", agent.OWN_PAST_FOCUS_NOTE)
        self.assertIn("没写明的细节", agent.OWN_PAST_FOCUS_NOTE)

    def test_past_questions_get_cards_and_note(self):
        for question, kind in self.QUESTIONS:
            with self.subTest(question=question):
                cards = []
                system = quiet(agent.compose_chat_system, [{"role": "user", "content": question}],
                               question, lore_cards=cards, turn_kind=kind, about_self=True)
                self.assertTrue(cards)
                self.assertIn(agent.OWN_PAST_FOCUS_NOTE, str(system))


if __name__ == "__main__":
    unittest.main()
