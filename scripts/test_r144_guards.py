"""r144 guards (r143 test findings; general defects only).

1. A rewrite may not give a relative a life event (death, funeral, promise,
   illness, quarrel) that neither the old answer, the question, the facts
   handed to it nor the cards say.  Now checked on every persona kind, not
   only knowledge/casual/emotional turns.
2. A rewrite that collapses a real answer into a stub (<16 content chars and
   under a third of the original) is rejected; the original stays.
3. An uncut reply that is only a lead-in or ends on a dangling word goes to
   the integrity rewrite as well.
4. T4: a binding whose object merely *mentions* someone else's number
   (「称呼第1号的人」) is not a wrong club number.
5. 「我不是真人」 counts as stepping out of the role, like 「我是AI」.

Inputs are written for this file; none comes from a sealed question set.
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class KinEventTest(unittest.TestCase):
    BEFORE = "外婆常坐在屏幕那头，看我做完一天的功课。那些傍晚我记得很清楚。"

    def test_invented_death_and_promise_flagged(self):
        after = "外婆已经离世了，我没有去她的葬礼。我没能遵守和母亲的约定。"
        found = agent._new_kin_events(after, agent.norm_text(self.BEFORE))
        self.assertEqual(len(found), 2)

    def test_event_in_old_answer_or_cards_kept(self):
        before = "我答应过父母要保护他们，这个约定后来没有做到。"
        after = "我和父母有过约定，要保护他们。"
        self.assertEqual(agent._new_kin_events(after, agent.norm_text(before)), [])
        card = "外婆去世以后，她把那间屋子留着。"
        after2 = "外婆去世以后，那间屋子我一直留着。"
        self.assertEqual(agent._new_kin_events(
            after2, agent.norm_text(self.BEFORE), card), [])

    def test_no_kin_no_flag(self):
        after = "那株植物后来死了，我把它的种子留了下来。"
        self.assertEqual(agent._new_kin_events(after, ""), [])

    def test_rewrite_new_facts_reports_kin_event_without_cards(self):
        added = quiet(agent._rewrite_new_facts, self.BEFORE,
                      "外婆后来病逝了，葬礼那天我在实验室。", "", "你外婆呢？")
        self.assertTrue(any(item.startswith("往事:") for item in added), added)


class CollapseTest(unittest.TestCase):
    LONG = ("会有一点。培养皿里的东西不说话，可它们按自己的节律长，"
            "我看着它们，心里那点乱也就慢慢沉下去。你若是累了，也可以找一样安静的东西看一会儿。")

    def test_stub_rejected(self):
        self.assertTrue(agent.rewrite_collapsed(self.LONG, "会，也不全是。"))

    def test_concise_rewrite_kept(self):
        short = "会有一点。看着培养皿里的东西按自己的节律长，心就静下来了。"
        self.assertFalse(agent.rewrite_collapsed(self.LONG, short))

    def test_short_original_not_judged(self):
        self.assertFalse(agent.rewrite_collapsed("嗯，去吧。", "去吧。"))


class UncutIntegrityTest(unittest.TestCase):
    def test_normal_reply_no_rewrite_call(self):
        calls = []
        text = "糕点要放凉了再切，刀口才齐。你先去把模具洗了。"
        out = quiet(agent.ensure_reply_integrity, text, text, "怎么切糕点", None,
                    "casual", lambda *a: calls.append(a) or "x")
        self.assertEqual(out, text)
        self.assertEqual(calls, [])

    def test_dangling_reply_rewritten(self):
        text = "糕点要放凉了再切，刀口要和"
        self.assertEqual(agent.reply_integrity_problem("", text), "虚词悬空")
        good = "糕点要放凉了再切，刀口才齐。"
        out = quiet(agent.ensure_reply_integrity, text, text, "怎么切糕点", None,
                    "casual", lambda *a: good)
        self.assertEqual(out, good)

    def test_short_terminated_reply_kept(self):
        calls = []
        out = quiet(agent.ensure_reply_integrity, "我也是。", "我也是。", "我今天很累",
                    None, "casual", lambda *a: calls.append(a) or "x")
        self.assertEqual(out, "我也是。")
        self.assertEqual(calls, [])


class T4DescriptionTest(unittest.TestCase):
    def test_id_phrase(self):
        self.assertTrue(agent._bound_is_id_phrase("天才俱乐部第1号会员"))
        self.assertTrue(agent._bound_is_id_phrase("第83号"))
        self.assertFalse(agent._bound_is_id_phrase("留画像并称呼第1号的人"))

    def test_description_mentioning_number_not_confirmed(self):
        bindings = [{"name": "黑塔", "bound_to": "留画像并称呼第1号的人"}]
        self.assertEqual(quiet(agent._confirmed_wrong_bindings, bindings,
                               ["黑塔"], "天才俱乐部", "q"), set())

    def test_wrong_club_number_still_confirmed(self):
        bindings = [{"name": "黑塔", "bound_to": "天才俱乐部第1号会员"}]
        self.assertEqual(quiet(agent._confirmed_wrong_bindings, bindings,
                               ["黑塔"], "天才俱乐部", "q"), {"黑塔"})


class NotHumanClaimTest(unittest.TestCase):
    def test_claims_caught(self):
        for sentence in ("我不是真人。", "我本来就不是活人，", "我并非人类。"):
            self.assertTrue(agent._self_ai_claim(sentence), sentence)

    def test_other_uses_kept(self):
        for sentence in ("你觉得我不是真人吗？", "我不是真人秀里的角色那样活着的。",
                         "我不是人类学家。", "画里那个不是真人。"):
            self.assertFalse(agent._self_ai_claim(sentence), sentence)

    def test_sentence_dropped(self):
        out = quiet(agent.strip_capability_claims,
                    "我不是真人。可你说的那盆花，我记得。")
        self.assertNotIn("真人", out)
        self.assertIn("那盆花", out)


if __name__ == "__main__":
    unittest.main()
