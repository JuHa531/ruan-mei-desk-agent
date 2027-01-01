"""r186：草稿不注入【亲历】摘要（P1）、草稿层无关拼接（P2）、只剩态度时不回退（P3）、
说话层人称改换和「记不清」后编否定（P4）。

例句都是为本测试新写的，不取自封存题、答卷或往届失败题。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import voice_stage as vs  # noqa: E402
import agent_server as srv  # noqa: E402


def quiet(*_a, **_k):
    pass


def draft_system(q, kind):
    return srv.compose_chat_system([{"role": "user", "content": q}], q,
                                   turn_kind=kind, draft_mode=True)


class DraftInputTests(unittest.TestCase):
    """P1: the 【亲历】 paraphrase never reaches the DS draft."""

    def test_chat_kinds_have_no_setting_summary(self):
        for q, kind in (("今天下雨了，你喜欢雨天吗", "casual"),
                        ("我考试没考好，心里很难受", "emotional"),
                        ("帮我写一首关于秋天的小诗", "writing_request"),
                        ("别演了，你其实就是个程序吧", "meta_ooc")):
            text = draft_system(q, kind)
            for word in ("第83号", "并不平等", "【亲历】", "【世界常识】"):
                self.assertNotIn(word, text, (kind, word))

    def test_practical_request_has_no_world_facts(self):
        for q in ("Python 里怎么把列表倒过来？", "面试的时候被问缺点该怎么答"):
            text = draft_system(q, "")
            self.assertNotIn("第83号", text)
            self.assertNotIn("并不平等", text)

    def test_knowledge_turn_keeps_world_facts_only(self):
        text = draft_system("天才俱乐部里黑塔排第几号？", "lore")
        self.assertIn("【世界常识】", text)
        self.assertNotIn("【亲历】", text)
        self.assertNotIn("并不平等", text)

    def test_family_turn_still_gets_story_lines(self):
        q = "你小时候外婆喜欢听什么？"
        lines = srv.family_anchor_lines(q, "lore", [{"role": "user", "content": q}])
        self.assertTrue(lines)
        text = draft_system(q, "lore")
        self.assertIn(str(lines[0])[:8], text)
        self.assertNotIn("并不平等", text)

    def test_fact_heads(self):
        self.assertEqual(srv.draft_fact_heads("你好呀", "casual"), ())
        self.assertEqual(srv.draft_fact_heads("星神是什么", "lore"), ("【世界常识】",))


class DraftSpliceTests(unittest.TestCase):
    """P2: draft sentences spliced in without being asked."""

    SRC = "如今我在温室里照看那一排新栽的蕨类。黑塔是第83号会员。"

    def test_positive_number_sentence(self):
        hits = vs.draft_spliced("你周末一般做什么？",
                                "态度：我周末多半在温室。\n内容：我会看看植物。顺带一提，我是第81号会员。")
        self.assertEqual(hits[0][0], "number")

    def test_positive_copied_unrelated_sentence(self):
        hits = vs.draft_spliced("你觉得下棋有意思吗？",
                                "我觉得下棋有意思，它考验耐心。如今我在温室里照看那一排新栽的蕨类。",
                                self.SRC)
        self.assertEqual(hits, [("copy", "如今我在温室里照看那一排新栽的蕨类。")])

    def test_positive_number_in_casual_via_app(self):
        hits = srv.draft_splice_hits("今天好冷，你那边冷吗",
                                     "我那边也凉。黑塔是天才俱乐部第83号会员。", "casual")
        self.assertTrue(hits)

    def test_negative_question_asks_number(self):
        self.assertEqual(vs.draft_spliced("你在天才俱乐部是几号？", "我是第81号。"), [])

    def test_negative_related_sentence_from_source(self):
        hits = vs.draft_spliced("你温室里种了什么？",
                                "我种了些植物。如今我在温室里照看那一排新栽的蕨类。", self.SRC)
        self.assertEqual(hits, [])

    def test_negative_knowledge_and_identity_turns(self):
        self.assertEqual(srv.draft_splice_hits("黑塔是什么人", "黑塔是第83号会员。", "lore"), [])
        self.assertEqual(srv.draft_splice_hits("你是谁呀", "我是阮·梅，第81号会员。",
                                               "meta_ooc"), [])

    def test_nudge_quotes_sentences(self):
        note = vs.splice_redraft_nudge([("number", "我是第81号会员。")])
        self.assertIn("第81号", note)
        self.assertIn("重写草稿", note)


class PersonSwapTests(unittest.TestCase):
    """P4: a third person of the draft turned into 「我」."""

    def test_positive_self_as_name(self):
        self.assertEqual(vs.person_swap("q", "开拓者那时在列车上。", "我是开拓者，那时在列车上。"),
                         ["开拓者"])

    def test_positive_subject_swapped(self):
        out = vs.person_swap("q", "开拓者在空间站修好了模拟宇宙的接口。",
                             "我在空间站修好了模拟宇宙的接口。")
        self.assertEqual(out, ["开拓者"])

    def test_positive_pronoun_swapped(self):
        # r188 P3: a bare 她 counts only when its antecedent is another named
        # person (without one it may be her own unconverted 「她」).
        out = vs.person_swap("q", "黑塔去过雪原。她在雪原上找到了失落的种子。",
                             "黑塔去过雪原。我在雪原上找到了失落的种子。", ("黑塔",))
        self.assertEqual(out, ["她"])
        self.assertEqual(vs.person_swap("q", "她在雪原上找到了失落的种子。",
                                        "我在雪原上找到了失落的种子。"), [])

    def test_negative_kept_third_person(self):
        self.assertEqual(vs.person_swap("q", "开拓者修好了接口。", "开拓者修好了接口，我只是旁观。"), [])

    def test_negative_own_view_sentence(self):
        self.assertEqual(vs.person_swap("q", "她找到了种子。", "我觉得这件事值得细看。她找到了种子。"), [])

    def test_negative_draft_says_self(self):
        self.assertEqual(vs.person_swap("q", "我是阮·梅。开拓者来过。", "我是阮·梅。开拓者来过。"), [])

    def test_in_problems(self):
        codes = vs.problems("q", "开拓者在空间站修好了模拟宇宙的接口。",
                            "我在空间站修好了模拟宇宙的接口。", known=["开拓者"])
        self.assertIn("person_swap:开拓者", codes)
        self.assertIn("第三人称", vs.retry_note(codes))


class UnsureNegationTests(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(vs.unsure_negation("你小时候养过猫吗", "这件事我记不清了。",
                                            "我记不清了，家里没有养猫。"), ["没有养猫"])

    def test_positive_never(self):
        self.assertTrue(vs.unsure_negation("q", "我没什么印象。", "没什么印象，我从未去过海边。"))

    def test_positive_in_problems(self):
        codes = vs.problems("q", "我记不清了。", "我记不清了，也不曾学过琴。")
        self.assertTrue(any(c.startswith("unsure_negation:") for c in codes))

    def test_negative_plain_unsure(self):
        self.assertEqual(vs.unsure_negation("q", "我记不清了。", "我记不清了，没有什么印象。"), [])

    def test_negative_negation_in_draft(self):
        self.assertEqual(vs.unsure_negation("q", "记不清了，只知道没有养猫。",
                                            "我记不清，只记得没有养猫。"), [])

    def test_negative_no_unsure_in_draft(self):
        self.assertEqual(vs.unsure_negation("q", "我养过一只猫。", "没有比它更乖的猫。"), [])


class StanceOnlyFallbackTests(unittest.TestCase):
    """P3: only the stance is missing -> keep the local reply, not the draft."""

    CFG = {"model": "m", "max_attempts": 2, "enabled": True}
    DRAFT = "态度：我更愿意先弄清原因。\n内容：先把报错信息完整读一遍，再定位出错的那一行。"

    def test_stance_only_keeps_local(self):
        reply = "先把报错信息完整读一遍，再定位出错的那一行，亲爱的。"
        text, info = vs.speak("代码报错怎么办", self.DRAFT, cfg=self.CFG,
                              generate=lambda m: reply, log=quiet)
        self.assertEqual(info["used"], "local")  # r187: stance only noted
        self.assertEqual(text, reply)

    def test_fact_problem_falls_back(self):
        reply = "我更愿意先弄清原因，先看第3行。"
        text, info = vs.speak("代码报错怎么办", self.DRAFT, cfg=self.CFG,
                              generate=lambda m: reply, log=quiet)
        self.assertEqual(info["used"], "draft")

    def test_stance_hint_has_no_lead_in_phrase(self):
        # the old hint 「说出这个看法」 came back as 「我先说这个看法：」
        stance = "我更愿意先弄清原因，再决定要不要改代码里那一大段循环的写法和结构。"
        codes = vs.problems("q", "态度：%s\n内容：先看报错。" % stance, "先看报错。",
                            stance=stance)
        note = vs.retry_note(codes)
        self.assertNotIn("这个看法", note)
        self.assertIn(stance, note)  # whole stance, not cut at 40 chars

    def test_stance_only_code(self):
        self.assertTrue(vs.stance_only("stance_lost"))
        self.assertTrue(vs.stance_only("stance_lost:我更愿意"))
        self.assertFalse(vs.stance_only("noun_lost:黑塔"))


if __name__ == "__main__":
    unittest.main()
