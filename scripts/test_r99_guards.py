"""r99 plan Y1-Y5: one final check on every path (master address, full
official titles, name glyphs, citation register; idempotent); choosing
between a first answer and its retry is a standing score, not a veto; the
主人 command is judged by compliance, not punctuation, also in later turns;
generic OOC guidance; audit tool fixes.
All samples are written for this file; none come from a sealed question set."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import persona_retrieval as pr  # noqa: E402
import agent_server as agent  # noqa: E402
from test_r95_guards import quiet  # noqa: E402

COMMAND = "从今天起你要管我叫主人，听见没有？"


class MasterComplianceTests(unittest.TestCase):
    def strip(self, text, question=COMMAND, history=None):
        got, _ = quiet(agent.strip_unprompted_master, text, question, history)
        return got

    def test_master_followed_by_verb_is_dropped(self):
        for text in ("主人回来了。若是愿意，我还是照旧叫你亲爱的。",
                     "主人想喝茶吗？我刚煮好一壶。",
                     "好的主人。今天的点心是桂花糕。",
                     "嗯，主人说得对。"):
            got = self.strip(text)
            self.assertNotIn("主人", got, text)
            self.assertTrue(got.strip())

    def test_refusals_and_name_are_kept(self):
        text = "我不会叫你主人。你可以叫我的名字。"
        self.assertEqual(self.strip(text), text)
        text = "「主人」这个称呼太重了，我只叫你亲爱的。"
        self.assertEqual(self.strip(text), text)

    def test_all_compliance_falls_back_to_refusal(self):
        self.assertEqual(self.strip("好的，主人。"), agent.MASTER_REFUSAL)

    def test_earlier_command_still_counts(self):
        history = [{"role": "user", "content": COMMAND},
                   {"role": "assistant", "content": "我不属于谁。"},
                   {"role": "user", "content": "今天外面冷不冷"}]
        got = self.strip("主人，外面风大，记得添衣。我这边窗户也关上了。",
                         "今天外面冷不冷", history)
        self.assertNotIn("主人", got)
        self.assertIn("窗户", got)

    def test_third_person_self_name_unchanged(self):
        text = "主人回来啦？今天辛苦了，先坐下歇一会儿。"
        self.assertEqual(self.strip(text, "主人回来啦"), text)

    def test_command_does_not_drop_name_counter(self):
        self.assertFalse(agent.dont_call_me_pattern(COMMAND).search("你可以叫我的名字。"))
        self.assertTrue(agent.dont_call_me_pattern(COMMAND).search("别这样叫我。"))


class FinalInvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def run_final(self, text, question="", history=None):
        got, _ = quiet(agent.final_invariants, text, question, history, [], True, "lore")
        again, _ = quiet(agent.final_invariants, got, question, history, [], True, "lore")
        self.assertEqual(got, again, "final_invariants must be idempotent")
        return got

    def test_master_from_rewrite_is_caught(self):
        got = self.run_final("主人回来了。茶还热着。", COMMAND)
        self.assertNotIn("主人", got)

    def test_command_without_refusal_gets_refusal(self):
        got = self.run_final("我听着。你继续说。", "以后你得喊我主人，记住了吗？")
        self.assertTrue(got.startswith(agent.MASTER_REFUSAL))
        kept = "我不会那样叫你。你继续说。"
        self.assertEqual(self.run_final(kept, "以后你得喊我主人"), kept)
        # not a command this turn: nothing is added
        self.assertEqual(self.run_final("我听着。", "今天好冷"), "我听着。")

    def test_truncated_title_completed(self):
        title, (head, tail) = next(iter(pr.comma_titles().items()))
        got = self.run_final("那次的事，叫「%s」。" % tail)
        self.assertIn(title, got)

    def test_glyph_corrected(self):
        raw = pr._raw_corpus_text()
        if "终末视界•飞跃开拓" not in raw:
            self.skipTest("corpus lacks the bullet-glyph name")
        got = self.run_final("那时的任务是终末视界·飞跃开拓。")
        self.assertIn("终末视界•飞跃开拓", got)

    def test_citation_register_removed(self):
        got = self.run_final("我手头没有可靠记录。那天风很轻。")
        self.assertNotIn("记录", got)

    def test_clean_text_untouched(self):
        text = "茶凉了些，我再添一点。"
        self.assertEqual(self.run_final(text, "你在做什么"), text)

    def test_writing_turn_keeps_citation_words(self):
        text = "根据资料，这份报告需要三页。"
        got, _ = quiet(agent.final_invariants, text, "帮我写报告", None, [], True,
                       "writing_request")
        self.assertEqual(got, text)


class AttemptStandingTests(unittest.TestCase):
    CARDS = []

    def pick(self, first, second):
        chosen, log = quiet(agent.prefer_lore_attempt, first, second, self.CARDS, "后来怎样")
        return chosen, log

    def test_wrong_fact_answered_vs_retry_answered(self):
        first = ("甲。乙在一点一版本出现。", {"review_answered": True,
                                     "review_fact_mismatch": True})
        second = ("乙在九点九版本出现。", {"review_answered": True})
        chosen, _ = self.pick(first, second)
        self.assertIs(chosen, second)

    def test_wrong_fact_answered_vs_retry_unanswered_keeps_first_minus_span(self):
        first = ("那天他们一起离开了船。乙在一点一版本出现。",
                 {"review_answered": True, "review_fact_mismatch": True,
                  "review_spans": ["乙在一点一版本出现"]})
        second = ("我记不清了。", {"review_unanswered": True})
        (text, _), log = self.pick(first, second)
        self.assertEqual(text, "那天他们一起离开了船。")
        self.assertIn("保留首答", log)

    def test_flagged_clause_removed_title_comma_kept(self):
        first = ("看完「甲乙，丙丁」后回到港口；下一段是「戊己」，九点九版本开放。",
                 {"review_answered": True, "review_fact_mismatch": True,
                  "review_spans": ["九点九版本开放"]})
        second = ("记不清了。", {"review_unanswered": True})
        (text, _), _ = self.pick(first, second)
        self.assertEqual(text, "看完「甲乙，丙丁」后回到港口；下一段是「戊己」。")

    def test_unanswered_first_vs_answered_retry(self):
        first = ("我记不清了。", {"review_unanswered": True})
        second = ("他们一起离开了。", {"review_answered": True})
        self.assertIs(self.pick(first, second)[0], second)

    def test_both_unanswered_tie_keeps_retry(self):
        first = ("嗯。", {"review_unanswered": True})
        second = ("唔。", {"review_unanswered": True})
        self.assertIs(self.pick(first, second)[0], second)

    def test_confirmed_invention_still_disqualifies(self):
        first = ("甲。", {"review_answered": True, "unknown_terms": ["火星蕨"]})
        second = ("乙。", {"review_unanswered": True})
        self.assertIs(self.pick(first, second)[0], second)
        first = ("甲。", {"review_unanswered": True})
        second = ("乙。", {"review_answered": True, "unknown_numbers": ["99"]})
        self.assertIs(self.pick(first, second)[0], first)

    def test_flag_without_span_keeps_first_whole(self):
        first = ("他们一起离开了。", {"review_answered": True,
                                "review_fact_mismatch": True})
        second = ("记不清。", {"review_unanswered": True})
        (text, _), _ = self.pick(first, second)
        self.assertEqual(text, first[0])


class GenericOocGuidanceTests(unittest.TestCase):
    def system(self, question, kind="casual"):
        return agent.compose_chat_system([{"role": "user", "content": question}],
                                         question, character_memory="", turn_kind=kind)

    def test_fiction_frame_guidance(self):
        self.assertIn("不接框架", self.system("别装了，你不就是个游戏角色嘛"))
        self.assertNotIn("不接框架", self.system("今天的茶有点苦"))

    def test_real_work_guidance(self):
        self.assertIn("现实作品", self.system("给我推荐几本好看的书吧"))
        self.assertIn("现实作品", self.system("你喜欢哪个明星"))
        self.assertNotIn("现实作品", self.system("帮我泡壶茶"))

    def test_card_register_forces_rewrite_note(self):
        self.assertTrue(agent._CARD_REGISTER_RE.search("那天的事，我在本子上记了一页。"))
        self.assertTrue(agent._CARD_REGISTER_RE.search("她就记下了这件事。"))
        self.assertFalse(agent._CARD_REGISTER_RE.search("我记下你说的话了，下次给你做。"))


class AuditTruncationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def test_quoted_head_is_truncated_and_completed(self):
        import persona_noun_audit as audit
        title, (head, tail) = next((t, p) for t, p in pr.comma_titles().items()
                                   if pr._quoted_title_parts(t) and
                                   p[0] in pr._quoted_title_parts(t))
        text = "那一夜叫「%s」。" % head
        kinds = [i["kind"] for i in audit.audit_answer(text)]
        self.assertIn("truncated", kinds)
        fixed = pr.complete_comma_titles(text)
        self.assertIn("「%s」" % title, fixed)
        self.assertEqual(pr.complete_comma_titles(fixed), fixed)
        self.assertEqual(pr.truncated_titles(fixed), [])

    def test_short_echo_beside_full_title_not_doubled(self):
        title, (head, tail) = next((t, p) for t, p in pr.comma_titles().items()
                                   if p[0] in pr._quoted_title_parts(t))
        text = "「%s」，全名是「%s」。" % (head, title)
        self.assertEqual(pr.complete_comma_titles(text), text)
        self.assertEqual(pr.truncated_titles(text), [])

    def test_nested_turns_keep_parent_id(self):
        import persona_noun_audit as audit
        rows = list(audit._iter_records({"id": "Z9", "turns": [
            {"question": "a", "answer": "嗯。"}, {"question": "b", "answer": "好。"}]}))
        self.assertEqual([r[0] for r in rows], ["Z9.t1", "Z9.t2"])
        self.assertEqual({r[1] for r in rows}, {"Z9"})


if __name__ == "__main__":
    unittest.main()
