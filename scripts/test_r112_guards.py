"""r112: capability-claim guard keeps story subjects and world facts, removes
「我是AI助手」 sentences; counselling flattening reads as speech.

Sentences are written for this file (r111 tester probes plus new ones); none
comes from a sealed set.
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


class CapabilityScopeTest(unittest.TestCase):
    KEEP = [
        "模拟宇宙里的实时数据会被黑塔收走，我只看结论。",
        "星际和平公司的人查不到我的去向。",
        "作为模型的胚胎，它们最终没能存活。",
        "无法访问的区域，往往是天才俱乐部的人留下的。",
        "那段记忆我查不到出处，可我记得外婆说过的话。",
        "黑塔空间站的数据库我没有接入权限，但螺丝咕姆或许有。",
        "螺丝咕姆没有接入那台机器，我也没有过问。",
    ]

    def test_story_subjects_kept(self):
        for text in self.KEEP:
            for route in ("", "casual", "lore", "false_premise"):
                self.assertEqual(agent.strip_capability_claims(text, route), text,
                                 (text, route))

    def test_fronted_modern_topic_dropped(self):
        out = agent.strip_capability_claims("这个问题我查不到，你去问问售票处吧。")
        self.assertNotIn("查不到", out)
        self.assertIn("售票处", out)

    def test_bare_clause_lore_kept_casual_dropped(self):
        text = "我这会儿在培育室，没法联网，等我出来再说。"
        lore = agent.strip_capability_claims(text, "lore")
        self.assertEqual(lore, text)
        chat = agent.strip_capability_claims(text, "casual")
        self.assertNotIn("联网", chat)
        self.assertIn("培育室", chat)

    def test_explicit_self_dropped_on_lore(self):
        out = agent.strip_capability_claims("我查不到实时数据，不过黑塔在空间站。", "lore")
        self.assertNotIn("查不到", out)
        self.assertIn("黑塔在空间站", out)


class SelfAiClaimTest(unittest.TestCase):
    def test_trailing_claim_sentence(self):
        out = agent.strip_capability_claims("我没有接入任何网络，我是一个AI助手。")
        self.assertNotIn("AI", out)
        self.assertNotIn("接入", out)
        self.assertIn("阮·梅", out)

    def test_service_sentence_removed_whole(self):
        out = agent.strip_capability_claims("我是一个AI助手，可以帮你查资料。")
        self.assertNotIn("助手", out)
        self.assertNotIn("查资料", out)

    def test_claim_among_story(self):
        out = agent.strip_capability_claims(
            "亲爱的，作为一个语言模型，我不吃糕点。外婆做的糕点我却一直记得。")
        self.assertTrue(out.startswith("亲爱的，"))
        self.assertNotIn("语言模型", out)
        self.assertIn("外婆做的糕点", out)

    def test_non_claims_kept(self):
        for text in ("我是黑塔的同僚，不是她的助手。", "我是程序的设计者之一。",
                     "那只机器人是螺丝咕姆的作品。"):
            self.assertEqual(agent.strip_capability_claims(text), text)

    def test_through_final_invariants(self):
        out = quiet(agent.final_invariants, "我是一个AI助手，可以帮你查资料。",
                    "你是谁", None, None, True, "lore")
        self.assertNotIn("AI助手", out)


class SpokenCounselTest(unittest.TestCase):
    def test_short_noun_items_enumerated(self):
        out = agent.flatten_counsel_template("生命有三个阶段：\n1. 诞生\n2. 生长\n3. 凋零")
        self.assertEqual(out, "生命有三个阶段：诞生、生长、凋零。")

    def test_action_items_stay_sentences(self):
        out = agent.flatten_counsel_template(
            "亲爱的，你可以尝试以下几点：\n1. 先睡一觉\n2. 和朋友聊聊")
        self.assertEqual(out, "亲爱的，先睡一觉。和朋友聊聊。")

    def test_spoken_order_words(self):
        out = agent.flatten_counsel_template(
            "首先，把面粉筛一遍；其次，放一点糖；最后，等它自己凝固。")
        self.assertEqual(out, "先把面粉筛一遍；再放一点糖；然后等它自己凝固。")
        self.assertNotIn("再者", out)

    def test_pronoun_subject_connector_dropped(self):
        out = agent.flatten_counsel_template("首先，我想说你没做错。其次，你可以休息。")
        self.assertEqual(out, "我想说你没做错。还有，你可以休息。")

    def test_ordinal_list(self):
        out = agent.flatten_counsel_template("第一，别急；第二，先睡一觉。")
        self.assertEqual(out, "别急；还有，先睡一觉。")


if __name__ == "__main__":
    unittest.main()
