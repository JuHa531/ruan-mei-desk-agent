"""r126: real-world source names must not reach the prompt or the answer.

r125 acceptance: an answer said 「「四末说」是千星纪游记下厄兆先锋流传的一则预言」
— a trailer series name (corpus locator) used as an in-world chronicler — and
another kept the guard caution 「镜头只说明预告展示过他们」.  Also covers the
trailing bare fragments 「是辜负。」「两个人。」.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import persona_retrieval as retrieval  # noqa: E402
import agent_server as agent  # noqa: E402

SOURCE_WORDS = ("千星纪游", "PV", "公告", "官网", "HoYoWiki", "Modelfile",
                "宣传", "预告", "这段记录", "当前记录", "角色可以", "不得将")


class PromptSourceLabelTest(unittest.TestCase):
    def test_corpus_locator_is_not_a_prompt_heading(self):
        card = {"id": "corpus:x", "kind": "corpus", "title": "千星纪游PV说明",
                "text": "四末说是厄兆先锋流传的预言。"}
        context = retrieval.build_context([card])
        self.assertTrue(context.startswith("【往事】"), context)
        self.assertNotIn("千星纪游", context)

    def test_source_like_titles_are_neutral(self):
        for title in ("1.6版本公告", "HoYoWiki成员表", "ruanmei.Modelfile 表达",
                      "官方角色页", "官方新闻索引", "2.0匹诺康尼介绍"):
            self.assertEqual(retrieval.prompt_title({"title": title}), "往事", title)

    def test_in_world_titles_are_kept(self):
        self.assertEqual(retrieval.prompt_title({"title": "寓言、预言与事实"}),
                         "寓言、预言与事实")
        self.assertEqual(
            retrieval.prompt_title({"title": "角色故事二：父母、名字与「智识」"}),
            "父母、名字与「智识」")

    def test_source_clause_is_dropped_from_card_text(self):
        text = "国服千星纪游说明将四末说标为预言，纳努克动机的答案无人知晓。"
        cleaned = retrieval.sanitize_prompt_text(text)
        self.assertNotIn("千星纪游", cleaned)
        self.assertIn("纳努克", cleaned)

    def test_no_injected_card_carries_source_words(self):
        """Every card the retriever can inject is checked, not a question list."""
        for card in retrieval.load_cards():
            line = retrieval.build_context([card])
            for word in ("千星纪游", "HoYoWiki", "Modelfile", "这段记录",
                         "当前记录", "角色可以", "不得将", "宣传镜头"):
                self.assertNotIn(word, line, (card["id"], line[:80]))


class RuntimeDataWordingTest(unittest.TestCase):
    def test_runtime_overrides_have_no_record_talk(self):
        data = json.loads((ROOT / "data" / "world_lore_runtime.json")
                          .read_text(encoding="utf-8"))
        texts = list((data.get("summary_overrides") or {}).values())
        texts += [str(e.get("summary") or "") for e in data.get("entries") or []]
        for text in texts:
            for word in ("这段记录", "当前记录", "社区", "已核实的设定"):
                self.assertNotIn(word, text, text)

    def test_voice_overrides_have_no_trailer_talk(self):
        data = json.loads((ROOT / "data" / "persona" / "card_voice_overrides_v1.json")
                          .read_text(encoding="utf-8"))
        for entry in data["entries"]:
            summary = str(entry.get("summary") or "")
            for word in SOURCE_WORDS:
                self.assertNotIn(word, summary, (entry.get("id"), summary))


class AnswerRealSourceTest(unittest.TestCase):
    def test_chronicler_framing_is_removed(self):
        got = retrieval.strip_record_talk("「四末说」是千星纪游记下厄兆先锋流传的一则预言。")
        # r135: a one-clause source sentence is dropped whole (fixed line).
        self.assertEqual(got, retrieval.NEUTRAL_FALLBACK)

    def test_notice_framing_is_removed(self):
        self.assertEqual(retrieval.strip_record_talk("版本公告里写着，她是第81号。"),
                         "她是第81号。")

    def test_trailer_caution_sentence_is_removed(self):
        self.assertEqual(
            retrieval.strip_record_talk("「挥掷千星的筹码」是千星城一章的标题。"
                                        "镜头只说明预告展示过他们。"),
            "「挥掷千星的筹码」是千星城一章的标题。")
        self.assertEqual(
            retrieval.strip_record_talk("知更鸟与砂金出场，宣传镜头只能说明预告展示过他们。"),
            "知更鸟与砂金出场。")

    def test_detector_reports_mentions(self):
        self.assertTrue(retrieval.real_source_mentions("千星纪游记下的预言"))
        self.assertFalse(retrieval.real_source_mentions("厄兆先锋流传的预言"))

    def test_user_asked_name_is_kept(self):
        # r135 (planning 2(d)): she may refer to the user's source, not cite it.
        question = "千星纪游PV里讲了什么？"
        answer = "你说的千星纪游PV我没看过，四末说倒是听过。"
        self.assertEqual(retrieval.strip_record_talk(answer, question), answer)
        self.assertFalse(retrieval.real_source_mentions(answer, question))
        cited = "千星纪游PV里讲的是四末说。"
        self.assertEqual(retrieval.strip_record_talk(cited, question), retrieval.NEUTRAL_FALLBACK)

    def test_ordinary_words_untouched(self):
        for text in ("这本书记录了一些事。", "她展示过刺绣。", "把资料收好。",
                     "预告里说了什么呢。"):
            self.assertEqual(retrieval.strip_record_talk(text), text)

    def test_answer_only_meta_is_not_emptied(self):
        text = "宣传镜头只能说明预告展示过他们。"
        self.assertTrue(retrieval.strip_real_source_talk(text))

    def test_server_wrapper_is_wired(self):
        self.assertNotIn("千星纪游",
                         agent.strip_real_source_talk("那是千星纪游记下的预言。"))


class TailFragmentTest(unittest.TestCase):
    def test_copied_story_reply_tail(self):
        cards = [{"text": "他问：「是什么？」她答：「是辜负。」"}]
        self.assertEqual(agent.strip_bare_reply_fragment("我没有守住约定。是辜负。",
                                                         "", cards),
                         "我没有守住约定。")

    def test_bare_count_tail(self):
        # r129: a count of people is an answer and stays (r128 review);
        # a copied bare count line with no person in it still goes.
        cards = [{"text": "他数了数培养皿。\n三个。"}]
        self.assertEqual(agent.strip_bare_reply_fragment("实验已经分组完毕。三个。",
                                                         "", cards),
                         "实验已经分组完毕。")
        text = "只有她和黑塔。两个人。"
        self.assertEqual(agent.strip_bare_reply_fragment(text, "", cards), text)

    def test_count_kept_when_asked(self):
        text = "只有她和黑塔。两个人。"
        self.assertEqual(agent.strip_bare_reply_fragment(text, "一共有几个人？"), text)

    def test_interjections_and_self_kept(self):
        for text in ("那天下雨。是吗？", "门开着。是我。", "是我。",
                     "她说：是辜负。他们没能遵守约定。", "好。是的。"):
            self.assertEqual(agent.strip_bare_reply_fragment(text), text, text)

    def test_only_fragment_kept(self):
        self.assertEqual(agent.strip_bare_reply_fragment("是辜负。"), "是辜负。")


if __name__ == "__main__":
    unittest.main()
