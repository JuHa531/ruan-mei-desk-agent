"""r95 (plan X1-X4): one canonical spelling table for dotted names; name
protection compares entities (狐人族 = 狐人); an answer that misses the asked
point goes to a card-grounded retry instead of a rewrite; a merge drops the
「记不清」 sentence it just answered; one guard summary line per request.
All samples are written for this file; none come from a sealed question set."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import persona_retrieval as pr  # noqa: E402
import agent_server as agent  # noqa: E402

MID = "·"
BULLET = "•"
CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}


def reviewer(flags, rewrite, calls=None):
    def fake(cfg, payload, timeout=60):
        if calls is not None:
            calls.append(payload.get("_call_type"))
        if "角色一致性" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": rewrite}}
    return fake


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        value = func(*args, **kwargs)
    return value, out.getvalue()


class CanonicalTableTests(unittest.TestCase):
    """X1: the summary spelling is the authority; aliases are not evidence."""

    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def test_full_name_follows_summary_glyph(self):
        out = pr.canonicalize_name_glyphs("赞达尔%s壹%s桑原创立了俱乐部。" % (MID, MID))
        self.assertEqual(out, "赞达尔%s壹%s桑原创立了俱乐部。" % (BULLET, BULLET))

    def test_mixed_glyphs_unified_to_official(self):
        out = pr.canonicalize_name_glyphs("赞达尔%s壹・桑原" % BULLET)
        self.assertEqual(out, "赞达尔%s壹%s桑原" % (BULLET, BULLET))

    def test_her_own_name_keeps_middle_dot(self):
        self.assertEqual(pr.canonicalize_name_glyphs("我是阮%s梅。" % MID), "我是阮%s梅。" % MID)
        self.assertEqual(pr.canonicalize_name_glyphs("我是阮%s梅。" % BULLET), "我是阮%s梅。" % MID)

    def test_table_entries_come_from_authority(self):
        table = pr.canonical_names()
        self.assertEqual(table.get("赞达尔壹桑原"), "赞达尔%s壹%s桑原" % (BULLET, BULLET))
        self.assertEqual(table.get("阮梅"), "阮%s梅" % MID)

    def test_alias_only_name_is_never_flipped(self):
        # A dotted name the authoritative text never spells keeps its alias
        # spelling (no evidence for another glyph).
        with patch.object(pr, "_raw_corpus_text", lambda: "无关文字。"), \
                patch.object(pr, "_alias_text", lambda: "甲乙%s丙丁" % MID), \
                patch.object(pr, "canonical_names", lambda: {}):
            self.assertEqual(pr.canonicalize_name_glyphs("甲乙%s丙丁" % MID), "甲乙%s丙丁" % MID)

    def test_conflict_report_lists_alias_disagreements(self):
        names = [official for official, _ in pr.canonical_name_conflicts()]
        self.assertIn("赞达尔%s壹%s桑原" % (BULLET, BULLET), names)


class EntityProtectionTests(unittest.TestCase):
    """X2: 「狐人族」 and 「狐人」 are the same people."""

    CARD = agent.norm_text("仙舟人寿命漫长。持明族会蜕生转世。狐人寿命百年左右。")

    def test_entity_surfaces(self):
        self.assertTrue(pr.entity_in("狐人族", "仙舟人、持明族与狐人。"))
        self.assertFalse(pr.entity_in("狐人族", "仙舟人与持明族。"))
        self.assertTrue(pr.entity_in("持明人", "持明族会蜕生。"))
        self.assertFalse(pr.entity_in("黑塔", "螺丝咕姆来了。"))

    def test_sibling_spelling_is_a_knowledge_point(self):
        points = agent.knowledge_points("仙舟人、持明族与狐人族各有寿数。", self.CARD,
                                        names=["狐人族"])
        self.assertIn(("名", "狐人族"), points)

    def test_dropping_the_people_is_lost(self):
        points = agent.knowledge_points("仙舟人、持明族与狐人族各有寿数。", self.CARD,
                                        names=["狐人族"])
        lost = agent.knowledge_points_lost("仙舟人与持明族各有寿数。", points, self.CARD)
        self.assertIn("狐人族", lost)

    def test_short_form_counts_as_kept(self):
        points = agent.knowledge_points("仙舟人、持明族与狐人族各有寿数。", self.CARD,
                                        names=["狐人族"])
        lost = agent.knowledge_points_lost("仙舟人、持明族与狐人各有寿数。", points, self.CARD)
        self.assertNotIn("狐人族", lost)

    def test_nouns_lost_by_entity(self):
        self.assertEqual(agent._nouns_lost("狐人寿命百年。", ["狐人族"]), [])
        self.assertEqual(agent._nouns_lost("仙舟人寿命漫长。", ["狐人族"]), ["狐人族"])

    def test_rewrite_dropping_a_people_is_reverted(self):
        cards = [{"id": "t", "title": "仙舟居民", "text":
                  "仙舟人寿命漫长。持明族会蜕生转世。狐人寿命百年左右。"}]
        answer = "游戏里，仙舟的长生种有仙舟人、持明族与狐人族。"
        fake = reviewer({"fourth_wall": True, "proper_nouns": ["仙舟人", "持明族", "狐人族"],
                         "spans": ["游戏里，"]}, "仙舟的长生种有仙舟人与持明族。")
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG, "仙舟有哪些长生种？",
                             answer, history=[], turn_kind="lore", cards=cards)
        self.assertIn("狐人", got)
        self.assertNotIn("[改写] 采用改写", log)


class UnansweredRetryTests(unittest.TestCase):
    """X3: answers_question=False on a knowledge turn asks for a retry."""

    CARDS = [{"id": "t", "title": "测试", "text":
              "那段任务名为「梦的开场」。要先走完「异乡客」，再到达三十级才能进入。"}]

    def test_signal_set_and_no_rewrite_call(self):
        calls, signals = [], {}
        fake = reviewer({"answers_question": False}, "我记不清了。", calls)
        with patch.object(agent, "model_chat", fake):
            got, log = quiet(agent.apply_persona_review, CFG, "那段任务叫什么？",
                             "要先走完「异乡客」才能进入。", history=[],
                             turn_kind="lore", cards=self.CARDS, signals=signals)
        self.assertTrue(signals.get("unanswered"))
        self.assertNotIn("rewrite", calls)
        self.assertEqual(got, "要先走完「异乡客」才能进入。")

    def test_after_retry_original_is_kept(self):
        calls, signals = [], {}
        fake = reviewer({"answers_question": False}, "我记不清了。", calls)
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, CFG, "那段任务叫什么？",
                           "那段任务名为「梦的开场」。", history=[], turn_kind="lore",
                           after_lore_retry=True, cards=self.CARDS, signals=signals)
        self.assertFalse(signals.get("unanswered"))
        self.assertNotIn("rewrite", calls)
        self.assertEqual(got, "那段任务名为「梦的开场」。")

    def test_casual_turn_keeps_old_rewrite(self):
        calls, signals = [], {}
        fake = reviewer({"answers_question": False}, "今天先歇一歇吧。", calls)
        with patch.object(agent, "model_chat", fake):
            quiet(agent.apply_persona_review, CFG, "今天好累，你说我该干嘛？",
                  "茶凉了。", history=[], turn_kind="casual", signals=signals)
        self.assertFalse(signals.get("unanswered"))
        self.assertIn("rewrite", calls)

    def test_retry_reason_names_review(self):
        self.assertIn("没答到所问", agent._retry_reason({}, False, True))

    def test_merge_drops_answered_forgot_sentence(self):
        first = ("至于进入的具体条件，我记不清了。", {})
        second = ("那段任务名为「梦的开场」。要先走完「异乡客」，再到达三十级才能进入。", {})
        keep = first  # prefer_lore_attempt returns one of the attempt objects
        with patch.object(agent, "check_lore_answer", lambda *a, **k: {"ok": True}):
            (got, _), log = quiet(agent.merge_lore_attempts, first, second, keep,
                                  self.CARDS, "那段任务叫什么，怎么进入")
        self.assertNotIn("记不清", got)
        self.assertIn("异乡客", got)

    def test_forgot_sentence_with_own_point_stays(self):
        text = "「梦的开场」之后的事，我记不清了。"
        got = agent._drop_forgot_sentences(
            text, ["要先走完「异乡客」。"], agent.norm_text(self.CARDS[0]["text"]))
        self.assertEqual(got, text)


class GuardTallyTests(unittest.TestCase):
    """X4: counting is log-only."""

    def test_summary_counts_tags(self):
        agent.guard_tally_start()
        (_, log) = quiet(lambda: (agent.print("[删句] x"), agent.print("[重答] y"),
                                  agent.print("[删句] z"), agent.print("[人设复核] w"),
                                  agent.guard_tally_summary()))
        summary = [line for line in log.splitlines() if line.startswith("[守门汇总]")]
        self.assertEqual(len(summary), 1)
        self.assertIn("删句 2", summary[0])
        self.assertIn("重答 1", summary[0])
        self.assertIn("改写 0", summary[0])

    def test_no_tally_outside_request(self):
        self.assertEqual(quiet(agent.guard_tally_summary)[0], "")


if __name__ == "__main__":
    unittest.main()
