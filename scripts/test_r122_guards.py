"""r122: 「X本人是…第N号」 talks about X, not her; bare version numbers are
not wrapped in 〔〕.  Sentences are written for this file; none comes from a
sealed set.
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


LEAD = "这件事要分开看，外面走动的只是分身。"


class OtherPersonSelfWordStays(unittest.TestCase):
    KEEP = [
        "黑塔本人是天才俱乐部第83号成员，人偶只是分身。",
        "螺丝咕姆本人属于天才俱乐部，编号排在第76号。",
        "斯蒂芬本人在天才俱乐部里排第84号。",
        "她本人是天才俱乐部的成员，不常露面。",
    ]

    def test_keep(self):
        for s in self.KEEP:
            with self.subTest(s=s):
                self.assertFalse(agent._SELF_ID_CLAUSE_RE.search(s))
                out = quiet(agent.strip_unsolicited_intro, LEAD + s,
                            "外面那个就是她本人吗？", "lore")
                self.assertIn(s, out)


class OwnProfileStillDropped(unittest.TestCase):
    DROP = [
        "我是天才俱乐部第81号会员。",
        "本人是天才俱乐部第81号。",
        "我本人在天才俱乐部的编号是81。",
        "亲爱的，我是阮·梅，天才俱乐部的一员。",
    ]

    def test_drop(self):
        for s in self.DROP:
            with self.subTest(s=s):
                out = quiet(agent.strip_unsolicited_intro, LEAD + s,
                            "今天的培养皿怎么样？", "casual")
                self.assertNotIn(s, out)
                self.assertIn("分身", out)


class VersionBrackets(unittest.TestCase):
    def test_unwrap(self):
        f = agent.strip_version_brackets
        self.assertEqual(f("那是〔4.5〕版本的事。"), "那是4.5版本的事。")
        self.assertEqual(f("见［4.2］之后"), "见4.2之后")
        self.assertEqual(f("[3.1] 起"), "3.1 起")

    def test_leave_other_brackets(self):
        f = agent.strip_version_brackets
        for s in ["〔注〕这是旁注", "〔4〕单个数字", "〔第4.5章〕", "版本4.5"]:
            self.assertEqual(f(s), s)

    def test_final_invariants_applies(self):
        out = quiet(agent.final_invariants, "那是〔4.5〕之后的事。", "问题",
                    None, None, True, "lore")
        self.assertNotIn("〔", out)
        self.assertIn("4.5", out)


if __name__ == "__main__":
    unittest.main()
