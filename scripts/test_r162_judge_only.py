"""r162: the family anchor only judges; the reply is re-said, not patched.

P1 ``verify`` drops a failed sentence whole and never splices story text in;
   faithful retellings stay as written, invented ones (person swapped, action
   added, feeling added) are flagged;
P2 ``settle_family_anchor``: any failed sentence -> one whole re-say; after
   the re-say a still-failing sentence is dropped; empty -> fallback;
P3 the persona review's ``offtopic_tail`` / ``meta_quote`` drop that sentence
   whole; ``strip_source_text_meta`` covers 「没有写明」「细节不添」;
P4 a member number handed on by 「称这位…」 or owned by a member named in the
   same sentence is not "repaired";
P5 a rewrite may not turn her 「记不清」 into 「无人知晓」.

Every sample sentence is written for this test; none comes from a sealed
question, an answer sheet or an earlier failed item.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor as fa  # noqa: E402
import world_lore  # noqa: E402
from test_r95_guards import CFG, CLEAN, quiet  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def check(answer, question=""):
    return fa.verify(answer, STORY, strict=True, question=question, quotes=STORY)


class JudgeOnlyVerifyTests(unittest.TestCase):
    def test_faithful_retelling_kept_as_written(self):
        text = "父母彼此相爱，却也时常争执。"
        clean, report = check(text, "你父母感情好吗？")
        self.assertEqual(clean, text)
        self.assertFalse(fa.needs_retry(report))

    def test_invented_sentences_flagged_and_never_replaced(self):
        for text in ("外婆给我买点心吃，她的爱是最好的。",       # person swapped
                     "外婆满头银发，常常牵着我去河边散步。",     # action added
                     "父亲的皮靴很大，他一直为我骄傲。"):       # feeling added
            clean, report = check(text, "说说你的家人吧。")
            self.assertEqual(report["replaced"], [], text)
            self.assertTrue(fa.needs_retry(report), text)
            for line in STORY:
                if fa.first_person(line):
                    self.assertNotIn(fa.first_person(line), clean, text)

    def test_mixed_reply_keeps_good_sentence_and_still_asks_retry(self):
        text = "父母彼此相爱，却也时常争执。外婆常常牵着我去河边散步。"
        clean, report = check(text, "说说你的家人吧。")
        self.assertIn("时常争执", clean)
        self.assertNotIn("河边", clean)
        self.assertTrue(fa.needs_retry(report))
        self.assertIn("河边", fa.retry_note(report))
        self.assertIn("整段", fa.retry_note(report))

    def test_aftermath_reasons_do_not_ask_retry(self):
        report = {"kept": 1, "tagged": 0, "replaced": [],
                  "dropped": [("后来。", "fragment"), ("还有。", "orphan"),
                              ("我也喜欢花。", "extra_attitude")]}
        self.assertFalse(fa.needs_retry(report))
        self.assertEqual(fa.failed_sentences(report), [])


class SettleStepTests(unittest.TestCase):
    LINES = STORY[2:6]
    GOOD = "父母彼此相爱，却也时常争执。"
    BAD = "外婆常常牵着我去河边散步。"

    def step(self, text, nudged):
        return quiet(agent.settle_family_anchor, text, "说说你的家人吧。", "family",
                     self.LINES, None, nudged)

    def test_first_failure_asks_one_whole_resay(self):
        step, log = self.step(self.GOOD + self.BAD, False)
        self.assertEqual(step["action"], "retry")
        self.assertIn("河边", step["note"])
        self.assertIn("整段重说一次", log)

    def test_resay_passes(self):
        step, log = self.step(self.GOOD, True)
        self.assertEqual(step["action"], "keep")
        self.assertEqual(step["text"], self.GOOD)
        self.assertIn("重说结果：全部通过", log)

    def test_resay_still_failing_drops_sentence_only(self):
        step, log = self.step(self.GOOD + self.BAD, True)
        self.assertEqual(step["action"], "keep")
        self.assertEqual(step["text"], self.GOOD)
        self.assertIn("整句删", log)
        self.assertNotIn("换原句", log)

    def test_empty_after_drop_falls_back(self):
        step, log = self.step(self.BAD, True)
        self.assertEqual(step["action"], "keep")
        self.assertEqual(step["text"],
                         fa.fallback_line(self.LINES) or agent.FAMILY_EMPTY_LINE)
        self.assertTrue(step["text"])
        self.assertIn("删后为空", log)

    def test_lore_route_resays_once(self):
        # r164: lenient routes are re-said once too, then drop.
        step, _ = quiet(agent.settle_family_anchor, self.BAD, "外婆是谁？", "lore",
                        self.LINES, [], False)
        self.assertEqual(step["action"], "retry")
        step, _ = quiet(agent.settle_family_anchor, self.BAD, "外婆是谁？", "lore",
                        self.LINES, [], True)
        self.assertEqual(step["action"], "keep")

    def test_no_fragment_left(self):
        step, _ = self.step(self.GOOD + "外婆常常牵着我去河边散步，那时候。", True)
        self.assertFalse(any(fa.is_fragment(s) for s in fa.sentences(step["text"])))


def review_fake(flags):
    def fake(cfg, payload, timeout=60):
        if "角色一致性" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": "改写版。"}}
    return fake


class ReviewExtraFieldTests(unittest.TestCase):
    def run_review(self, flags, answer, question="窗台上的蕨类怎么养？"):
        with patch.object(agent, "model_chat", review_fake(flags)):
            return quiet(agent.apply_persona_review, CFG, question, answer,
                         history=[], turn_kind="casual")

    def test_parser_reads_new_fields(self):
        parsed = agent._parse_review_json(
            '{"offtopic_tail": true, "offtopic_quote": "甲。", "meta_quote": "乙。"}')
        self.assertTrue(parsed["offtopic_tail"])
        self.assertEqual(parsed["offtopic_quote"], "甲。")
        self.assertEqual(parsed["meta_quote"], "乙。")
        empty = agent._parse_review_json("{}")
        self.assertFalse(empty["offtopic_tail"])
        self.assertEqual(empty["meta_quote"], "")
        for key in ("offtopic_tail", "offtopic_quote", "meta_quote"):
            self.assertIn(key, agent.PERSONA_REVIEW_SYSTEM)

    def test_offtopic_tail_dropped_whole(self):
        answer = "蕨类喜阴，土要常润，别让正午的光直晒。叶尖发黄就少浇些。那年冬天我在冰川上走了很远。"
        got, log = self.run_review({"offtopic_tail": True,
                                    "offtopic_quote": "那年冬天我在冰川上走了很远。"}, answer)
        self.assertNotIn("冰川", got)
        self.assertIn("别让正午的光直晒", got)
        self.assertIn("[删句] 无关尾句(复核)", log)

    def test_offtopic_quote_not_at_end_kept(self):
        answer = "蕨类喜阴，土要常润。叶尖发黄就少浇些。别让正午的光直晒。"
        got, log = self.run_review({"offtopic_tail": True,
                                    "offtopic_quote": "蕨类喜阴，土要常润。"}, answer)
        self.assertIn("蕨类喜阴", got)
        self.assertIn("不删", log)

    def test_meta_quote_dropped_and_flag_cleared(self):
        answer = "蕨类喜阴，土要常润，别让正午的光直晒。这里没写明该用哪种土。"
        got, log = self.run_review({"meta_talk": True,
                                    "meta_quote": "这里没写明该用哪种土。"}, answer)
        self.assertNotIn("没写明", got)
        self.assertNotEqual(got, "改写版。")
        self.assertIn("[删句] 元话语(复核)", log)

    def test_strip_source_text_meta_variants(self):
        f = agent.strip_source_text_meta
        self.assertEqual(f("外公后来去了哪里，旧事里没有写明。", "外公呢？"),
                         "外公后来去了哪里，我记不清了。")
        self.assertEqual(f("母亲带我看过冰川。别的细节不添。", "母亲呢？"),
                         "母亲带我看过冰川。")
        self.assertEqual(f("那年我很小，其余细节我就不补了。", "小时候呢？"),
                         "那年我很小。")
        # the user asked about text itself: untouched
        self.assertIn("没有写明", f("原文里没有写明。", "这段原文怎么翻译？"))


class EntityNumberTests(unittest.TestCase):
    def test_number_handed_on_is_kept(self):
        text = "厅里挂着一幅画像。黑塔称这位天才俱乐部第1号为俱乐部的开创者。"
        self.assertEqual(world_lore.repair_lore_entity_numbers(text), text)
        self.assertEqual(world_lore.lore_entity_number_conflicts(text), [])

    def test_wrong_own_number_still_fixed(self):
        got = world_lore.repair_lore_entity_numbers("黑塔是天才俱乐部第81号成员。")
        self.assertIn("第83号", got)
        self.assertNotIn("第81号", got)


class UnknowableRewriteTests(unittest.TestCase):
    def test_claim_detected(self):
        self.assertTrue(agent.claims_unknowable("外公去了哪里，我记不清了。",
                                                "外公去了哪里，无人知晓。"))
        self.assertFalse(agent.claims_unknowable("这件事无人知晓。", "此事无人知晓。"))
        self.assertFalse(agent.claims_unknowable("我记不清了。", "我不太记得了。"))

    def test_final_gate_vetoes(self):
        self.assertEqual(agent.final_rewrite_problem("那天的事我记不清了。",
                                                     "那天的事无从得知。"),
                         "记不清改成无人知晓")

    def test_persona_rewrite_keeps_original(self):
        answer = "那天外婆说了什么，我记不清了。很高兴为您服务。"

        def fake(cfg, payload, timeout=60):
            if "角色一致性" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(dict(
                    CLEAN, assistant_tone=True, spans=["很高兴为您服务。"]),
                    ensure_ascii=False)}}
            return {"message": {"content": "那天外婆说了什么，无人知晓。"}}
        with patch.object(agent, "model_chat", fake):
            got, _ = quiet(agent.apply_persona_review, CFG, "外婆那天说了什么？",
                           answer, history=[], turn_kind="casual")
        self.assertNotIn("无人知晓", got)
        self.assertIn("无人知晓", agent.PERSONA_REWRITE_SYSTEM)



class LoopCounterTests(unittest.TestCase):
    def test_turn_counter_not_shadowed(self):
        # r162 self-test: a local named ``step`` replaced the loop counter and
        # every later re-answer crashed with an empty reply.
        import inspect
        import re
        src = inspect.getsource(agent)
        start = src.index("\n                step = -1")
        end = src.index('emit({"type": "done"})', start)
        assigns = re.findall(r"\n\s+step\s*=(?!=)", src[start:end])
        self.assertEqual(assigns, ["\n                step ="])


class PronounDoerTests(unittest.TestCase):
    def test_pronoun_takes_relative_named_earlier(self):
        text = "母亲带我去过的地方，我记得最清楚的是巨大的冰川星球，那时她严苛地要求我。"
        self.assertIn(("母亲", "要求", "我", False), fa.role_tuples(text))
        clean, report = check(text, "母亲带你去过哪些地方？")
        self.assertEqual(report["dropped"], [])

    def test_pronoun_for_wrong_relative_still_caught(self):
        text = "外婆带我去看戏，那时她严苛地要求我。"
        self.assertIn(("外婆", "要求", "我", False), fa.role_tuples(text))
        clean, report = check(text, "外婆对你怎样？")
        self.assertTrue(fa.needs_retry(report))


if __name__ == "__main__":
    unittest.main()
