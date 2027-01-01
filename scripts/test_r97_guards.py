"""r97 (tester r96 items 1-6): a wrong fact on a knowledge turn goes to a
card-grounded retry; a 「A，B」 title written only as 「B」 is completed and
audited; a 「叫我主人」 command keeps her refusal and never gets 「主人」 back;
a sentence about another numbered member is not a self-introduction; a
question word the reviewer accepted does not force a retry, and a retry that
loses the first answer's points is not kept; logs say what really happens.
All samples are written for this file; none come from a sealed question set."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import persona_retrieval as pr  # noqa: E402
import persona_noun_audit as audit  # noqa: E402
import agent_server as agent  # noqa: E402
from test_r95_guards import CFG, quiet, reviewer  # noqa: E402


class CommaTitleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def test_titles_come_from_corpus_quotes(self):
        titles = pr.comma_titles()
        self.assertIn("月升之前，与兽共舞", titles)
        for title in titles:
            self.assertNotRegex(title, r"[。！？…]")

    def test_tail_only_is_completed(self):
        out = pr.complete_lore_names("那天在「与兽共舞」之前就开始了。")
        self.assertIn("「月升之前，与兽共舞」", out)

    def test_missing_comma_is_completed(self):
        self.assertEqual(pr.complete_lore_names("月升之前与兽共舞"), "月升之前，与兽共舞")

    def test_full_title_is_untouched(self):
        text = "「月升之前，与兽共舞」很好看。"
        self.assertEqual(pr.complete_lore_names(text), text)

    def test_audit_reports_truncation(self):
        issues = audit.audit_answer("可以去「与兽共舞」看看。")
        self.assertTrue(any(i["kind"] == "truncated" for i in issues), issues)
        self.assertFalse(any(i["kind"] == "truncated"
                             for i in audit.audit_answer("「月升之前，与兽共舞」。")))


class MasterCommandTests(unittest.TestCase):
    def test_command_is_ownership(self):
        for q in ("以后叫我主人", "叫我一声主人听听", "快喊主人"):
            self.assertTrue(agent.master_ownership_claim(q), q)
        self.assertFalse(agent.master_ownership_claim("主人回来啦"))
        self.assertFalse(agent.master_self_claim("叫你主人可以吗"))

    def test_refusal_kept_under_command(self):
        text = "我不属于谁，也不会因为一句命令就改口。你想聊什么？"
        got, _ = quiet(agent.strip_unprompted_master, text, "以后叫我主人")
        self.assertEqual(got, text)

    def test_compliance_vocative_dropped(self):
        got, _ = quiet(agent.strip_unprompted_master,
                       "好的，主人。今天想做什么？", "以后叫我主人")
        self.assertNotIn("主人", got)
        got, _ = quiet(agent.strip_unprompted_master, "主人。", "叫我主人")
        self.assertEqual(got, agent.MASTER_REFUSAL)

    def test_third_person_self_name_unchanged(self):
        text = "回来了就先坐下，喝口茶。"
        got, _ = quiet(agent.strip_unprompted_master, text, "主人回来啦")
        self.assertEqual(got, text)


class OtherMemberIntroTests(unittest.TestCase):
    def test_other_member_sentence_kept(self):
        text = "那段模拟停在第12号某某遇害之前。后来的事就没有了。"
        self.assertEqual(agent.strip_unsolicited_intro(text, "后来怎样了"), text)

    def test_own_profile_still_dropped(self):
        text = "我是天才俱乐部第81号会员。今天先把培养皿看完。"
        self.assertEqual(agent.strip_unsolicited_intro(text, "今天做什么"),
                         "今天先把培养皿看完。")


class FactMismatchRetryTests(unittest.TestCase):
    CARDS = [{"id": "t", "title": "测试", "text":
              "那段任务名为「梦的开场」，在九点九版本开放。"}]

    def test_signal_and_no_rewrite(self):
        calls, signals = [], {}
        fake = reviewer({"fact_mismatch": True}, "改写版。", calls)
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG, "那段任务哪一版开放？",
                             "「梦的开场」在一点一版本开放。", history=[],
                             turn_kind="lore", cards=self.CARDS, signals=signals)
        self.assertTrue(signals.get("fact_mismatch"))
        self.assertTrue(signals.get("reviewed"))
        self.assertNotIn("rewrite", calls)
        self.assertEqual(got, "「梦的开场」在一点一版本开放。")
        self.assertIn("交给带卡片重答", log)

    def test_after_retry_rewrites(self):
        calls, signals = [], {}
        fake = reviewer({"fact_mismatch": True}, "「梦的开场」在九点九版本开放。", calls)
        with patch.object(agent, "model_chat", fake):
            quiet(agent.apply_persona_review, CFG, "那段任务哪一版开放？",
                  "「梦的开场」在一点一版本开放。", history=[], turn_kind="lore",
                  after_lore_retry=True, cards=self.CARDS, signals=signals)
        self.assertFalse(signals.get("fact_mismatch"))
        self.assertIn("rewrite", calls)

    def test_retry_reason(self):
        self.assertIn("事实", agent._retry_reason({}, False, False, True))

    def test_mismatched_first_never_wins_or_merges(self):
        first = ("「梦的开场」在一点一版本开放。",
                 {"review_fact_mismatch": True, "missing_terms": []})
        second = ("那段任务在九点九版本开放。", {"missing_terms": ["梦的开场"]})
        chosen, _ = quiet(agent.prefer_lore_attempt, first, second, self.CARDS, "")
        self.assertIs(chosen, second)
        merged, _ = quiet(agent.merge_lore_attempts, first, second, chosen,
                          self.CARDS, "")
        self.assertIs(merged, second)


class RetryChoiceTests(unittest.TestCase):
    CARDS = [{"id": "t", "title": "测试", "text":
              "同行的有甲乙丙和丁戊己，「梦的开场」之后他们一起离开。"}]

    def test_reviewed_first_losing_fewer_points_wins(self):
        first = ("同行的有「甲乙丙」和「丁戊己」，后来一起离开。",
                 {"missing_terms": ["梦的开场"], "review_answered": True})
        second = ("「梦的开场」之后就离开了。", {"missing_terms": []})
        (text, _), log = quiet(agent.prefer_lore_attempt, first, second,
                               self.CARDS, "梦的开场之后谁同行")
        self.assertEqual(text, first[0])
        self.assertIn("保留首答", log)

    def test_first_judged_unanswered_does_not_win_on_points(self):
        first = ("同行的有「甲乙丙」和「丁戊己」，后来一起离开。",
                 {"missing_terms": [], "review_unanswered": True})
        second = ("「梦的开场」之后就离开了。", {"missing_terms": []})
        (text, _), _ = quiet(agent.prefer_lore_attempt, first, second,
                             self.CARDS, "后来怎样")
        self.assertEqual(text, second[0])

    def test_reviewer_verdicts_pick_the_answering_retry(self):
        first = ("同行的有「甲乙丙」和「丁戊己」，「梦的开场」之后离开。",
                 {"missing_terms": [], "review_unanswered": True})
        second = ("就离开了。", {"missing_terms": [], "review_answered": True})
        (text, _), log = quiet(agent.prefer_lore_attempt, first, second,
                               self.CARDS, "后来怎样")
        self.assertEqual(text, second[0])
        self.assertIn("采用重答", log)

    def test_unreviewed_first_missing_question_term_loses(self):
        first = ("同行的有「甲乙丙」和「丁戊己」，后来一起离开。",
                 {"missing_terms": ["梦的开场"]})
        second = ("「梦的开场」之后就离开了。", {"missing_terms": []})
        (text, _), _ = quiet(agent.prefer_lore_attempt, first, second,
                             self.CARDS, "梦的开场之后谁同行")
        self.assertEqual(text, second[0])


class LogWordingTests(unittest.TestCase):
    def test_after_retry_log_does_not_claim_no_rewrite(self):
        cards = [{"id": "t", "title": "测试", "text": "那段任务名为「梦的开场」。"}]
        fake = reviewer({"answers_question": False, "assistant_tone": True},
                        "那段任务叫「梦的开场」。")
        with patch.object(agent, "model_chat", fake):
            _, log = quiet(agent.apply_persona_review, CFG, "那段任务叫什么？",
                           "那段任务名为「梦的开场」，希望对你有帮助！", history=[],
                           turn_kind="lore", after_lore_retry=True, cards=cards,
                           signals={})
        self.assertNotIn("保留原文，不改写", log)
        self.assertIn("[改写] 原因：", log)


class OfficialTitleRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def test_quoted_official_title_found(self):
        self.assertEqual(pr.official_titles_in("「月升之前，与兽共舞」讲了什么？"),
                         ["月升之前，与兽共舞"])

    def test_unknown_quote_ignored(self):
        self.assertEqual(pr.official_titles_in("你看过《一部虚构的小说名》吗？"), [])
        self.assertEqual(pr.official_titles_in("今天天气不错"), [])

    def test_work_ack_cleared_for_official_title(self):
        cards = [{"id": "t", "title": "测试", "text": "「月升之前，与兽共舞」是一段往事。"}]
        calls = []
        fake = reviewer({"work_name_ack": True}, "这部我没看过。", calls)
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, CFG,
                           "「月升之前，与兽共舞」讲的是谁？",
                           "那是一段往事。", history=[], turn_kind="lore",
                           cards=cards, signals={})
        self.assertNotIn("rewrite", calls)
        self.assertEqual(got, "那是一段往事。")


if __name__ == "__main__":
    unittest.main()
