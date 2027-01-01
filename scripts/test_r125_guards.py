"""r125: spoken drafts must not carry a name slot such as 「我是本人」, a
「可以用下面这份」 lead is a template opening, and the prompts ask for no
numbered tip list / rulebook phrasing.  Sentences are written for this file;
none comes from a sealed set.
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


Q = "帮我写一段社团招新时的自我介绍"


class NameSlotTest(unittest.TestCase):
    def test_name_slot_clause_removed(self):
        out = quiet(agent.strip_template_lead,
                    "大家好，我是本人，平时喜欢种花。", Q)
        self.assertNotIn("我是本人", out)
        self.assertIn("大家好，平时喜欢种花。", out)

    def test_sentence_slot_leaves_no_double_stop(self):
        out = quiet(agent.strip_template_lead,
                    "喜欢安静的午后。我叫某某。也爱下棋。", Q)
        self.assertNotIn("某某", out)
        self.assertNotIn("。。", out)

    def test_underscore_and_xx_slots(self):
        for slot in ("XX", "＿＿", "某某"):
            out = quiet(agent.strip_template_lead,
                        "各位好，我的名字是%s，今天来报名。" % slot, Q)
            self.assertNotIn(slot, out)

    def test_real_benren_phrase_kept(self):
        out = quiet(agent.strip_template_lead, "这封信是我本人亲手写的。", Q)
        self.assertIn("我本人亲手写的", out)
        out = quiet(agent.strip_template_lead, "我是本人亲自去办的。", Q)
        self.assertIn("我是本人亲自去办的", out)

    def test_non_writing_turn_untouched(self):
        text = "我是本人，不是分身。"
        self.assertEqual(quiet(agent.strip_template_lead, text, "你是谁"), text)


class TemplateLeadTest(unittest.TestCase):
    def test_use_below_lead_dropped(self):
        for lead in ("可以用下面这份：", "你可以直接用下面这段。",
                     "可以照着下面这版改："):
            out = quiet(agent.strip_template_lead,
                        lead + "大家好，平时喜欢种花。", Q)
            self.assertNotIn(lead, out)
            self.assertIn("平时喜欢种花", out)


class PromptTextTest(unittest.TestCase):
    def test_writing_guidance_mentions_spoken_slot_and_tips(self):
        g = agent.WRITING_GUIDANCE
        self.assertIn("我是本人", g)
        self.assertIn("编号建议", g)

    def test_card_voice_forbids_manual_phrasing(self):
        self.assertIn("说明书式", agent.CARD_VOICE_GUIDANCE)


if __name__ == "__main__":
    unittest.main()
