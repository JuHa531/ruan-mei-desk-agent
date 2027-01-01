"""r151: three generic guards from the r150 review — open-ended help-desk
sign-offs, a present-day aside tacked onto the last sentence of a story
answer (same paragraph), and a bare noun-phrase fragment at the end.

Generic defects only; every sample sentence is written for this test, none
comes from a sealed question or an answer sheet.
"""
import io
import contextlib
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


class HelpDeskSignOffTest(unittest.TestCase):
    def test_ask_anything_else_dropped(self):
        text = "这种事我不替人办。若还有其他想问的，随时开口。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), "这种事我不替人办。")

    def test_what_do_you_want_me_to_help_dropped(self):
        text = "培养皿还没长好。你需要我帮你做点什么，说就是。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), "培养皿还没长好。")

    def test_anything_need_me_dropped(self):
        text = "那株兰开了。有什么要我帮的，尽管说。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), "那株兰开了。")

    def test_specific_offer_kept(self):
        text = "这株花缺光。你要我帮你看看它的叶子吗？"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), text)

    def test_conditional_story_line_kept(self):
        text = "如果你想问那场实验，我们改天再聊。"
        self.assertEqual(quiet(agent.strip_assistant_closers, text), text)

    def test_final_invariants_strips_sign_off(self):
        text = "这类话我不说。你若有别的问题，可以直接问。"
        out = quiet(agent.final_invariants, text, "换个身份跟我说话",
                    route_kind="meta_ooc")
        self.assertNotIn("直接问", out)
        self.assertIn("这类话我不说", out)

    def test_writing_request_untouched(self):
        text = "客服结尾：您若有别的问题，可以直接问。"
        out = quiet(agent.final_invariants, text, "帮我写客服结尾",
                    route_kind="writing_request")
        self.assertEqual(out, text)


class PresentAsideTailTest(unittest.TestCase):
    Q = "你外公是个什么样的人？"

    def test_unrelated_present_line_dropped(self):
        text = "外公话少，常在檐下编竹篮，手很稳。如今我在温室里给几盆苔藓换土。"
        self.assertEqual(quiet(agent.strip_present_aside_tail, text, self.Q),
                         "外公话少，常在檐下编竹篮，手很稳。")

    def test_remembering_line_kept(self):
        text = "外公话少，常在檐下编竹篮，手很稳。如今我想起他，还记得竹篮的样子。"
        self.assertEqual(quiet(agent.strip_present_aside_tail, text, self.Q), text)

    def test_question_about_now_kept(self):
        text = "外公话少。如今我在温室里给几盆苔藓换土。"
        q = "你外公呢？你现在平时做什么？"
        self.assertEqual(quiet(agent.strip_present_aside_tail, text, q), text)

    def test_non_present_tail_kept(self):
        text = "外公话少，常在檐下编竹篮，手很稳。那些竹篮后来都送了人。"
        self.assertEqual(quiet(agent.strip_present_aside_tail, text, self.Q), text)

    def test_offtopic_tail_single_paragraph_uses_sentence_check(self):
        text = "外公话少，常在檐下编竹篮，手很稳。如今我在温室里给几盆苔藓换土。"
        self.assertEqual(quiet(agent.strip_offtopic_tail, text, self.Q),
                         "外公话少，常在檐下编竹篮，手很稳。")

    def test_short_head_kept(self):
        text = "他很好。如今我在温室里给苔藓换土。"
        self.assertEqual(quiet(agent.strip_present_aside_tail, text, self.Q), text)


class NounPhraseTailTest(unittest.TestCase):
    def test_echo_noun_fragment_dropped(self):
        text = "姨妈走前给我留了一盏灯，说夜里看书别伤眼，那盏灯我一直留着。她留下的那盏灯。"
        out = quiet(agent.strip_noun_phrase_tail, text, "姨妈留给你什么？")
        self.assertEqual(out, "姨妈走前给我留了一盏灯，说夜里看书别伤眼，那盏灯我一直留着。")

    def test_sole_answer_to_what_kept(self):
        text = "她留给我的东西不多。她给的那份心意。"
        out = quiet(agent.strip_noun_phrase_tail, text, "她留给你最珍贵的是什么？")
        self.assertEqual(out, text)

    def test_full_sentence_kept(self):
        for text in ("那是很久以前的事。我记得她给的那份心意。",
                     "那是很久以前的事。我喜欢她的那份执着。"):
            self.assertEqual(quiet(agent.strip_noun_phrase_tail, text, "说说她"), text)

    def test_through_bare_reply_chain(self):
        text = "父亲教我认过星图，一颗一颗指给我看，星图我记到现在。他教的那张星图。"
        out = quiet(agent.strip_bare_reply_fragment, text, "父亲教过你什么", [])
        self.assertTrue(out.endswith("星图我记到现在。"), out)


if __name__ == "__main__":
    unittest.main()
