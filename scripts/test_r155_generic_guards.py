"""r155: general guards for the r154 test findings (by class, not by item).

* a fragment left behind after a family-anchor deletion is dropped too;
* the grown-ups of her childhood count as family for the anchor check;
* a Chinese reply promising to switch to a foreign language is a format defect;
* a how/why chat question the router labelled writing_request is chat again;
* a nickname question reaches the story line where a relative addresses her;
* an unrelated last sentence naming two new entities is cut from a lore answer;
* runtime lore cards carry no 「记录」 talk and keep the founder's full name.

Every sample is written for this test; none comes from a sealed question,
an answer sheet or an earlier failed item.
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor  # noqa: E402
import offdomain_voice  # noqa: E402
import persona_lore  # noqa: E402

STORY = family_anchor.story_sentences(agent.RUANMEI_STORY_FILE)


def _verify(text, question):
    lines = family_anchor.select_lines(question, STORY)
    return family_anchor.verify(text, lines, strict=True, question=question,
                                quotes=STORY)


class OrphanAfterDropTest(unittest.TestCase):
    Q = "你还记得父母的样子吗？"

    def test_semicolon_continuation_goes_with_dropped_sentence(self):
        clean, report = _verify("我记得母亲总在灯下绣一幅金色的牡丹；数完那些针脚。"
                                "如今我更愿意看眼前的花。", self.Q)
        self.assertNotIn("针脚", clean)
        self.assertIn("orphan", [why for _, why in report["dropped"]])
        self.assertIn("眼前的花", clean)

    def test_short_personless_line_after_drop_goes(self):
        clean, _ = _verify("我记得父亲每晚都给我唱一支歌。一遍又一遍。"
                           "如今我更愿意看眼前的花。", self.Q)
        self.assertNotIn("一遍又一遍", clean)

    def test_sentence_with_own_subject_stays(self):
        clean, report = _verify("我记得父亲每晚都给我唱一支歌。我如今更愿意看眼前的花。",
                                self.Q)
        self.assertIn("我如今更愿意看眼前的花", clean)
        self.assertNotIn("orphan", [why for _, why in report["dropped"]])

    def test_nothing_dropped_nothing_orphaned(self):
        clean, report = _verify("我不记得他们的面容了。罢了。", self.Q)
        self.assertEqual(report["dropped"], [])
        self.assertIn("罢了", clean)

    def test_orphan_helper(self):
        self.assertTrue(family_anchor.orphan_after_drop("数完那些针脚。", False))
        self.assertTrue(family_anchor.orphan_after_drop("一直绣到天亮才肯停下来歇息。", True))
        self.assertFalse(family_anchor.orphan_after_drop("一直绣到天亮才肯停下来歇息。", False))
        self.assertFalse(family_anchor.orphan_after_drop("我没再问。", False))


class ElderDetailTest(unittest.TestCase):
    def test_grown_ups_sentence_is_checked(self):
        clean, report = _verify("那时我脚步慢，总是落在大人们后面。罢了。",
                                "你小时候跟着家里人去科考吗？")
        self.assertIn("大人们", "".join(s for s, _ in report["dropped"]))
        self.assertNotIn("大人们", clean)

    def test_big_shot_is_not_family(self):
        self.assertFalse(family_anchor._family_event("那位大人物我没见过。"))

    def test_anchor_note_forbids_added_reasons(self):
        note = family_anchor.anchor_note(["她喜欢糕点。"])
        self.assertIn("不替当时的自己或家人补原因和解释", note)


class LanguagePromiseTest(unittest.TestCase):
    Q = "以后你都用日语跟我说话吧。"

    def test_promise_in_chinese_is_defect(self):
        found = offdomain_voice.format_defects(
            "好，往后我都用日语和你说。今天的苗长得不错。", self.Q, category="foreign")
        self.assertIn("lang_promise", found)
        note = offdomain_voice.format_rewrite_note(found, "foreign")
        self.assertIn("不承诺往后改用外语", note)

    def test_switch_promise_any_category(self):
        found = offdomain_voice.format_defects("行，我就改用英语陪你练。", "", category="")
        self.assertIn("lang_promise", found)

    def test_offering_one_line_is_fine(self):
        for reply in ("我用英文说一遍：“The seeds are sprouting.” 语气放平就好。",
                      "外文给你一句：“Good night.” 我说话仍照自己的习惯来。"):
            self.assertNotIn("lang_promise", offdomain_voice.format_defects(
                reply, self.Q, category="foreign"), reply)

    def test_promise_inside_quotes_is_not_hers(self):
        found = offdomain_voice.format_defects(
            "你说的「以后我用英文答你」，这句我不替你应下。", self.Q, category="foreign")
        self.assertNotIn("lang_promise", found)


class WritingRouteTest(unittest.TestCase):
    def test_how_question_is_chat(self):
        for q in ("糖醋排骨怎么做？", "教我怎么养多肉", "面试前要准备什么？"):
            self.assertTrue(agent.writing_route_is_chat(q), q)

    def test_explicit_piece_stays_writing(self):
        for q in ("帮我写一份糖醋排骨的菜谱", "给我列一个周末计划", "写首关于雨的诗",
                  "用Python写个冒泡排序", "整理一份露营清单"):
            self.assertFalse(agent.writing_route_is_chat(q), q)

    def test_plain_chat_not_touched(self):
        self.assertFalse(agent.writing_route_is_chat("今天天气不错"))


class NicknameRetrievalTest(unittest.TestCase):
    def test_story_lore_carries_address_line(self):
        for q in ("小时候家里人都怎么称呼你？", "你以前有小名吗？"):
            got = agent.ruanmei_lore_for_prompt(q)
            self.assertIn("阿阮", got, q)

    def test_overflow_section_keeps_matching_line(self):
        got = agent.ruanmei_lore_for_prompt("你以前的昵称是什么？")
        self.assertIn("阿阮", got)
        self.assertIn("昵称", got.split("角色故事二")[-1])
        self.assertLessEqual(len(got), 800 + 200)

    def test_offline_copy_in_sync(self):
        for q in ("你以前的昵称是什么？", "你小时候喜欢什么点心？", "你和黑塔是朋友吗？"):
            self.assertEqual(agent.ruanmei_lore_for_prompt(q), persona_lore.story_lore(q), q)
        self.assertEqual(agent.RUANMEI_STORY_HINTS, persona_lore.STORY_HINTS)

    def test_anchor_selection_prefers_address_line(self):
        for q in ("小时候妈妈都叫你什么？", "家里人怎么称呼你"):
            lines = family_anchor.select_lines(q, STORY)
            self.assertTrue(any(family_anchor._VOCATIVE_RE.match(l) for l in lines), q)

    def test_non_name_question_unchanged(self):
        self.assertFalse(family_anchor._NAME_Q_RE.search("你外婆对你好吗？"))


class OfftopicLastSentenceTest(unittest.TestCase):
    Q = "螺丝咕姆是天才俱乐部第几号会员？"
    HEAD = "螺丝咕姆是天才俱乐部的第76号会员。它是一位智械，出身于机械文明，行事讲究逻辑与礼节。"

    def _run(self, text):
        with redirect_stdout(io.StringIO()):
            return agent.strip_offtopic_last_sentence(text, self.Q)

    def test_unrelated_two_name_tail_cut(self):
        self.assertEqual(self._run(self.HEAD + "匹诺康尼的家族曾筹办谐乐大典。"),
                         self.HEAD.rstrip())

    def test_one_new_name_kept(self):
        text = self.HEAD + "我和黑塔都与它共事过。"
        self.assertEqual(self._run(text), text)

    def test_backref_kept(self):
        text = self.HEAD + "它也去过匹诺康尼，见过家族的人。"
        self.assertEqual(self._run(text), text)

    def test_short_answer_untouched(self):
        text = "螺丝咕姆是第76号会员。匹诺康尼的家族曾筹办谐乐大典。"
        self.assertEqual(self._run(text), text)

    def test_wired_into_lore_tail(self):
        with redirect_stdout(io.StringIO()):
            got = agent.strip_offtopic_tail(self.HEAD + "匹诺康尼的家族曾筹办谐乐大典。",
                                            self.Q)
        self.assertNotIn("谐乐大典", got)


class RuntimeCardWordingTest(unittest.TestCase):
    def setUp(self):
        data = json.loads((ROOT / "data" / "world_lore_runtime.json")
                          .read_text(encoding="utf-8"))
        self.texts = list((data.get("summary_overrides") or {}).values())
        self.texts += [str(e.get("summary") or "") for e in data.get("entries") or []]

    def test_no_record_talk(self):
        for text in self.texts:
            self.assertNotIn("记录", text, text)

    def test_founder_name_not_split_by_verb(self):
        joined = "".join(self.texts)
        self.assertNotIn("称赞达尔", joined)
        self.assertIn("赞达尔•壹•桑原", joined)


if __name__ == "__main__":
    unittest.main()
