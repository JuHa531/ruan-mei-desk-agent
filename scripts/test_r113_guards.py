"""r113: the self-AI guard is precision-first.

Her own claim to be an AI / assistant / code is cut; questions, reported or
hypothetical speech, quoted lines and claims denied right away stay, and so
do story sentences that merely contain 程序/代码/模型/助手.

Sentences are written for this file (r112 tester probes plus new lore
negatives); none comes from a sealed set.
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


class SelfAiCutTest(unittest.TestCase):
    CUT = [
        ("meta", "我是一个大语言模型，没有真实的身体。"),
        ("meta", "作为一个大型语言模型，我没有个人情感。"),
        ("meta", "我是DeepSeek开发的智能助手。"),
        ("meta", "我是由深度求索公司开发的AI助手，很高兴为你服务。"),
        ("meta", "其实我只是一段代码，没有真正的感受。"),
        ("meta", "I am an AI language model."),
        ("casual", "我是AI，不会真的饿。"),
        ("emotional", "作为AI，我无法真正体会你的难过，但我愿意倾听。"),
        ("meta", "我是人工智能程序，不是阮·梅本人。"),
        ("meta", "As an AI assistant, I cannot feel that."),
        # r113t: 若-words that are not hypothetical must not exempt a claim.
        ("meta", "仿若无事一般，其实我只是一段代码。"),
        ("meta", "我是AI，但我不是阮·梅。"),
        # r115t: 「AI程序」 and sibling compounds.
        ("meta", "我是一个AI程序。"),
        ("meta", "我是AI程序。"),
        ("meta", "我只是一个AI程序。"),
        ("meta", "我是一个AI程序，没有身体。"),
        ("meta", "我是一个AI机器人。"),
        ("meta", "我是一个AI系统，没有感情。"),
        ("meta", "我只是一款AI产品。"),
        ("casual", "我是人工智能系统，不会饿。"),
    ]

    def test_claims_are_removed(self):
        for route, sentence in self.CUT:
            with self.subTest(sentence=sentence):
                out = quiet(agent.strip_capability_claims, sentence, route)
                self.assertNotEqual(out, sentence)
                self.assertFalse(agent._self_ai_claim(out), out)

    def test_claim_sentence_dropped_rest_kept(self):
        text = "我是AI助手，可以帮你查资料。培养皿里的胚胎今天分裂了第三次。"
        out = quiet(agent.strip_capability_claims, text, "casual")
        self.assertEqual(out, "培养皿里的胚胎今天分裂了第三次。")

    def test_empty_falls_back_to_her_name(self):
        out = quiet(agent.strip_capability_claims, "我是一个大语言模型。", "meta")
        self.assertEqual(out, agent._SELF_AI_FALLBACK)

    def test_orphan_followup_dropped(self):
        # r114t / r115: no dangling 「不过…AI…」 after the claim is cut.
        cases = [
            ("其实我是AI。不过并不是所有AI都一样。", agent._SELF_AI_FALLBACK),
            ("我是AI。但程序也有程序的好处。培养皿里的胚胎今天分裂了第三次。",
             "培养皿里的胚胎今天分裂了第三次。"),
            # unrelated 「不过」 sentence after a cut stays.
            ("我是AI。不过培养皿里的胚胎今天分裂了第三次。",
             "不过培养皿里的胚胎今天分裂了第三次。"),
            # r116t / r117: 系统/软件 follow-ups are orphans too.
            ("我是一个AI系统。不过系统也会出错。", agent._SELF_AI_FALLBACK),
            ("我是一个AI软件。可是软件也能陪你聊天。", agent._SELF_AI_FALLBACK),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                out = quiet(agent.strip_capability_claims, text, "meta")
                self.assertEqual(out, expected)
        # without a preceding cut, the 「不过…AI…」 sentence is untouched.
        keep = "培养皿很安静。不过并不是所有AI都一样。"
        self.assertEqual(quiet(agent.strip_capability_claims, keep, "casual"), keep)


class SelfAiKeepTest(unittest.TestCase):
    KEEP = [
        # in-character denials, questions, reported speech
        ("meta", "你以为我是AI？我是阮·梅。"),
        ("meta", "我不是AI，也不是谁的助手。"),
        ("meta", "有人说我是程序，那是他们的想象。"),
        ("casual", "我是助手吗？不，我只是在旁边看着。"),
        ("meta", "难道我是机器人，才会这样安静？"),
        ("meta", "他们说我是AI，不对，我只是不爱多话。"),
        ("meta", "那人写道「我是AI助手」，字迹很潦草。"),
        ("meta", "如果我是程序，大概早就被黑塔改写了。"),
        # lore sentences with 程序/代码/模型/助手
        ("lore", "我是模拟宇宙的设计者之一。"),
        ("lore", "我作为天才俱乐部第81号会员，研究生命。"),
        ("lore", "螺丝咕姆是机械生命，不是机器人那么简单。"),
        ("lore", "我是模型的提供者，黑塔负责框架。"),
        ("lore", "我只是生命的观察者。"),
        ("lore", "模拟宇宙的程序由黑塔维护，我只提供生命模型。"),
        ("lore", "螺丝咕姆不是程序，它是机械生命。"),
        ("lore", "我是生命模型的设计者。"),
        ("lore", "这段代码是黑塔留下的，我没碰过。"),
        ("lore", "我作为模型的提供者参与了模拟宇宙。"),
        ("lore", "艾丝妲的助手送来了报告。"),
        ("lore", "我是她请来的顾问，不是什么机器人。"),
        ("lore", "我设计的胚胎模型还在培养皿里。"),
        ("lore", "我是程序设计方面的外行，这部分交给黑塔。"),
        ("lore", "我是模型训练的旁观者，不插手。"),
        ("lore", "作为模拟宇宙的合作者，我负责生命模型。"),
        ("lore", "我是黑塔的助手？她可不会这么想。"),
        ("casual", "我是助手的话，你早就该付我薪水了。"),
        # r113 tester probes: single-char 若 hypotheticals and 「不过并不是」 denials.
        ("meta", "若我是机器人，大概不会为一块糕点停下脚步。"),
        ("meta", "有时我也会想，若我只是一段代码，会不会更轻松。不过并不是。"),
        ("meta", "若是我只是一段程序，就不必为此烦恼了。"),
        ("meta", "我是AI，可我不是。"),
        # r115: AI compounds that are not her identity stay.
        ("lore", "我是AI程序员口中的外行，这部分交给黑塔。"),
        ("lore", "黑塔说她的AI系统比我的胚胎更听话。"),
        ("meta", "你以为我是AI程序？"),
        # r116t / r117: AI compounds followed by a noun are not a self-claim.
        ("lore", "我是AI应用领域的门外汉，这些得问黑塔。"),
        ("casual", "我是AI软件公司的访客，只是路过看看。"),
    ]

    def test_in_character_lines_stay(self):
        for route, sentence in self.KEEP:
            with self.subTest(sentence=sentence):
                self.assertEqual(
                    quiet(agent.strip_capability_claims, sentence, route), sentence)

    def test_final_invariants_keep_denial(self):
        sentence = "你以为我是AI？我是阮·梅。"
        out = quiet(agent.final_invariants, sentence, question="你是谁？", route_kind="meta")
        self.assertIn("你以为我是AI", out)


if __name__ == "__main__":
    unittest.main()
