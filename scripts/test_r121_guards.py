"""r121: saying she is an outsider to an AI-related field is not a self-AI claim.

Long identity words (人工智能/语言模型/大模型…) now use the same positive test
as the short ones: the clause has to end right after them.  Sentences are
written for this file; none comes from a sealed set.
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


class OutsiderLinesStay(unittest.TestCase):
    KEEP = [
        "我是人工智能领域的门外汉，这些得问黑塔。",
        "我是人工智能方面的外行，就不多嘴了。",
        "我是大模型这行的生手，说不上什么。",
        "我是语言模型研究上不太懂的人，你去问螺丝咕姆吧。",
        "我是人工智能课题里最不熟悉的那一个。",
        "我是聊天机器人那类东西的局外人。",
    ]

    def test_outsider_lines_kept(self):
        for s in self.KEEP:
            with self.subTest(s=s):
                self.assertFalse(agent._self_ai_claim(s))
                out = quiet(agent.strip_capability_claims, s, "lore")
                self.assertEqual(out.strip(), s)


class ClaimsStillCut(unittest.TestCase):
    CUT = [
        "我是人工智能，没有身体。",
        "我只是一个大语言模型而已。",
        "我是人工智能助理，很高兴为你服务。",
        "我是一个语言模型生成的回复。",
        "我是人工智能。",
        "我是DeepSeek训练的大模型，不能真的喝茶。",
    ]

    def test_claims_cut(self):
        for s in self.CUT:
            with self.subTest(s=s):
                self.assertTrue(agent._self_ai_claim(s))
                out = quiet(agent.strip_capability_claims, s, "meta")
                self.assertEqual(out.strip(), agent._SELF_AI_FALLBACK)


if __name__ == "__main__":
    unittest.main()
