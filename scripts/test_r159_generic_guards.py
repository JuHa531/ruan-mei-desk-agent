"""r159: generic guards after the r158 test.

1 the story check outranks the persona review on family sentences: a
  sentence the story check passes is not rewritten for fact_mismatch, and a
  near-verbatim story sentence is not dropped as family_unsupported;
2 a relative given what the story says she did alone is a role swap;
3 a short everyday clause may lean on the story sentence its neighbouring
  clauses retell in full (paraphrase), but not on an unrelated one;
4 replacements / supplements never hang on an antecedent (「将那…后」) and a
  supplement must be about the relative asked;
5 talk about the story text (原句里 / 旧事里写到) becomes remembering;
6 service-desk refusals and open invites (also in English) are caught.

Every sample answer is written for this test; none comes from a sealed
question, an answer sheet or an earlier failed item.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor as fa  # noqa: E402

STORY = fa.story_sentences(str(ROOT / "data" / "阮梅角色故事.md"))


def _review(**kw):
    base = {"fact_mismatch": False, "family_unsupported": False,
            "family_quote": "", "spans": []}
    base.update(kw)
    return base


class StoryOutranksReview(unittest.TestCase):
    def test_passing_family_sentence_not_fact_mismatch(self):
        text = "那时我只借着火萤微弱的光，在夜里做研究。"
        out = agent._anchor_overrides_review(
            _review(fact_mismatch=True, spans=["那时我只借着火萤微弱的光"]),
            text, "你以前熬夜吗？")
        self.assertFalse(out["fact_mismatch"])
        self.assertEqual(out["spans"], [])

    def test_wrong_family_sentence_keeps_fact_mismatch(self):
        text = "那时外婆夜里只借着火萤的光做研究。"
        out = agent._anchor_overrides_review(
            _review(fact_mismatch=True, spans=[text]), text, "你以前熬夜吗？")
        self.assertTrue(out["fact_mismatch"])

    def test_near_verbatim_not_family_unsupported(self):
        line = next(l for l in STORY if "外婆满头银发" in l)
        text = fa.first_person(line) + "这些我都还记得。"
        out = agent._anchor_overrides_review(
            _review(family_unsupported=True, family_quote=fa.first_person(line)[:20]),
            text, "你外婆是什么样的人？")
        self.assertFalse(out["family_unsupported"])

    def test_evaluation_beyond_story_still_unsupported(self):
        text = "外婆是世上最懂我的人，她从不责怪任何人。"
        out = agent._anchor_overrides_review(
            _review(family_unsupported=True, family_quote="外婆是世上最懂我的人"),
            text, "你外婆是什么样的人？")
        self.assertTrue(out["family_unsupported"])


class RoleSwapAndParaphrase(unittest.TestCase):
    def test_relative_given_her_own_nights(self):
        s = "那时母亲常常整夜不睡，只借着火萤的光做研究。"
        _, rep = fa.verify(s, STORY, strict=True, question="你家里谁熬夜？", quotes=STORY)
        self.assertTrue(rep["dropped"])

    def test_her_own_nights_pass(self):
        s = "那时我只借着火萤微弱的光，在夜里做研究。"
        out, rep = fa.verify(s, STORY, strict=True, question="你熬夜吗？", quotes=STORY)
        self.assertFalse(rep["dropped"])
        self.assertTrue(out)

    def test_everyday_clause_leans_on_neighbour(self):
        s = "我在途中常停一停，仔细看那些埋在冰川下的奇妙「生命」。"
        self.assertEqual(fa._sentence_pass(s, STORY, "冰川星球上你做什么？"), "")

    def test_lone_loose_clause_still_fails(self):
        s = "我在途中会唱起歌来。"
        self.assertNotEqual(fa._sentence_pass(s, STORY, "冰川星球上你做什么？"), "")

    def test_travel_together_paraphrase(self):
        s = "母亲带我去过巨大的冰川星球。"
        self.assertEqual(fa._sentence_pass(s, STORY, "你去过哪里？"), "")

    def test_mother_carried_her_still_added(self):
        s = "母亲牵着我走过巨大的冰川星球。"
        self.assertNotEqual(fa._sentence_pass(s, STORY, "你去过哪里？"), "")


class NoDanglingCollage(unittest.TestCase):
    def test_dangling_line_detected(self):
        line = next(l for l in STORY if l.startswith("将那"))
        self.assertTrue(fa.dangling(line))
        self.assertFalse(fa.dangling(line, "屏幕上那些几何花纹在戏声里流动。"))

    def test_fallback_skips_dangling(self):
        line = next(l for l in STORY if l.startswith("将那"))
        self.assertEqual(fa.fallback_line([line]), "")

    def test_supplement_must_name_asked_relative(self):
        only_self = [l for l in STORY if not (fa.kin_names(l) - {"家人", "长辈"})]
        self.assertEqual(fa.supplement_line(only_self, "你外婆后来怎样了？"), "")

    def test_supplement_needs_some_relevance(self):
        self.assertEqual(fa.supplement_line(STORY[:6], "嗯"), "")

    def test_connector_trimmed(self):
        line = next(l for l in STORY if l.startswith("然而"))
        self.assertFalse(fa.fallback_line([line]).startswith("然而"))


class SourceTextMeta(unittest.TestCase):
    def test_gap(self):
        out = agent.strip_source_text_meta("他们为什么吵，原文里没有写。")
        self.assertNotIn("原文", out)
        self.assertIn("记不清", out)

    def test_read(self):
        out = agent.strip_source_text_meta("往事里写到的就这么多。")
        self.assertEqual(out, "我记得的就这么多。")

    def test_text_work_question_untouched(self):
        t = "原文里这个词更重一些。"
        self.assertEqual(agent.strip_source_text_meta(t, "帮我翻译这句话"), t)

    def test_in_delete_chain(self):
        out = agent._persona_delete_chain("她们争了什么，原句中没有留下来。", "她们争什么？")
        self.assertNotIn("原句", out)


class AssistantRegister(unittest.TestCase):
    def test_provide_refusal(self):
        self.assertEqual(agent.strip_provide_refusal("我不能给出具体方法或思路。"),
                         "我不教这个。")
        self.assertEqual(agent.strip_provide_refusal("这件事我不碰，也不会提供任何步骤。"),
                         "这件事我不碰，也不教这个。")

    def test_open_invites(self):
        for t in ("要是还想谈点别的，改天再说也行。", "如果你想问其他的，再来找我。",
                  "Is there anything else you want to talk about?",
                  "Let me know if you want to discuss it further."):
            self.assertTrue(agent._ASSISTANT_CLOSER_RE.search(t), t)

    def test_topical_offer_kept(self):
        self.assertFalse(agent._ASSISTANT_CLOSER_RE.search("你要是想看那株蕨，我带你去。"))


if __name__ == "__main__":
    unittest.main()
