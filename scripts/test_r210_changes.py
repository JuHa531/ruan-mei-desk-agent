"""r210: replies are not cut after 「记不清」, fewer lost-word alarms, code is shown as drafted."""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import agent_server as app  # noqa: E402
import voice_stage as vs  # noqa: E402

KNOWN = ["黑塔", "翁法罗斯"]


def kinds(question, draft, reply):
    return [c for c in vs.problems(question, draft, reply, "", KNOWN)
            if c.split(":")[0] in ("noun_lost", "kin_lost")]


class LostWords(unittest.TestCase):
    def test_emphasis_quotes_may_be_rephrased(self):
        self.assertEqual(kinds("谁教你的？", "母亲是一位「科学家」，她教我。",
                               "是我母亲，她教我。"), [])

    def test_official_name_still_required(self):
        for draft in ("那里是「翁法罗斯」。", "那里是翁法罗斯。", "「去翁法罗斯看看」，有人说过。"):
            self.assertEqual(kinds("那是哪里？", draft, "那里很远。"), ["noun_lost:翁法罗斯"])

    def test_title_still_required(self):
        self.assertEqual(kinds("看什么书？", "我在读《冰川下的生命》。", "我在读一本书。"),
                         ["noun_lost:冰川下的生命"])

    def test_asked_relative_need_not_be_repeated(self):
        self.assertEqual(kinds("你父亲穿什么鞋？", "父亲穿一双皮靴。", "一双皮靴，很大。"), [])

    def test_relative_that_is_the_answer_is_required(self):
        self.assertEqual(kinds("谁给你买点心？", "是姨妈买的。", "是有人买的。"),
                         ["kin_lost:姨妈"])


class ReplyStage(unittest.TestCase):
    def reply(self, draft, said="本地模型说的话。"):
        self.calls = []

        def generate(base, model, messages, cfg, timeout=None):
            self.calls.append(messages)
            return said
        cfg = {"_voice_stage": dict(vs.load_config(), text_log=False)}
        with mock.patch.object(vs, "ollama_generate", generate), \
                mock.patch.object(vs, "record_latency"), \
                mock.patch.object(vs, "record_text"), redirect_stdout(io.StringIO()):
            return app.voice_stage_reply(cfg, "帮我看看。", draft, [], [])

    def test_code_is_kept_character_for_character(self):
        code = "```python\ndef f(a):\n    if a:\n        return a[0]  # [S1]\n```"
        out = self.reply("先空跑一遍。[S2]\n\n" + code + "\n用 `mv -n  \"$f\"` 防覆盖。")
        self.assertEqual(self.calls, [])
        self.assertIn(code, out)
        self.assertIn('`mv -n  "$f"`', out)
        self.assertNotIn("[S2]", out)

    def test_structured_code_draft_shows_no_labels(self):
        out = self.reply("态度：我习惯先空跑。\n内容：```sh\nls  -l\n```")
        self.assertEqual(out, "我习惯先空跑。\n```sh\nls  -l\n```")

    def test_plain_draft_still_goes_to_local_model(self):
        self.assertEqual(self.reply("本地模型说话。"), "本地模型说的话。")
        self.assertEqual(len(self.calls), 1)

    def test_nothing_is_cut_after_a_gap(self):
        text = "细节我记不清了。在父母的葬礼上，我穿一身全黑的丧服。"
        self.assertEqual(self.reply(text, said=text), text)


if __name__ == "__main__":
    unittest.main()
