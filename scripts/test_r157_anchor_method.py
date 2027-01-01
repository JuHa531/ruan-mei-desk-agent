"""r157: the family-story anchor changes method.

P1 the whole story is the evidence (fixed order, closest lines named);
P2 a failed sentence is replaced by its story sentence or dropped whole,
   never cut to a leading clause, and predicate-less remnants are dropped;
P3 matching: cited line +-1 window, verbatim quotations count as backed,
   a leading "I remember" frame is stripped, polarity is per clause and a
   relative given another relative's deed is caught;
P4 the persona review marks family judgments beyond the story
   (family_unsupported + family_quote) and the code drops that sentence;
P5 first_person keeps who-did-what over the whole story;
P6 a question written in English may be answered in English.

Every sample answer is written for this test; none comes from a sealed
question, an answer sheet or an earlier failed item.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor as fa  # noqa: E402
import offdomain_voice as ov  # noqa: E402
import persona_lore  # noqa: E402
from test_r95_guards import CFG, CLEAN, quiet  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def idx(fragment):
    return next(i for i, line in enumerate(STORY) if fragment in line)


def check(answer, question="", strict=True):
    return fa.verify(answer, STORY, strict=strict, question=question, quotes=STORY)


class WholeStoryNoteTests(unittest.TestCase):
    def test_lists_every_sentence_in_order_and_is_stable(self):
        lines = fa.select_lines("你外婆是个怎样的人？", STORY)
        note = fa.anchor_note(lines, STORY)
        for n, line in enumerate(STORY, 1):
            self.assertIn("S%d：%s%s" % (n, fa._speaker_label(line), line), note)
        self.assertEqual(note, fa.anchor_note(lines, STORY))
        self.assertIn("★", note)
        # the fixed story block comes before the per-question part
        self.assertLess(note.index("S%d：" % len(STORY)), note.index("★"))

    def test_star_numbers_point_at_selected_lines(self):
        lines = fa.select_lines("你姨妈待你怎样？", STORY)
        note = fa.anchor_note(lines, STORY)
        star = note[note.index("★"):].split("\n")[0]
        for line in lines:
            self.assertIn("S%d" % (STORY.index(line) + 1), star)

    def test_old_form_still_numbers_selection(self):
        lines = STORY[:3]
        self.assertIn("S3：%s" % STORY[2], fa.anchor_note(lines))

    def test_app_prompt_uses_whole_story(self):
        anchor = agent.family_anchor_lines("你小时候家里人对你怎么样？")
        self.assertTrue(anchor)
        note = fa.anchor_note(anchor, STORY)
        self.assertIn("S%d：" % len(STORY), note)


class ReplaceOrDropTests(unittest.TestCase):
    def test_tag_indexes_whole_story(self):
        n = idx("没有掉一滴眼泪") + 1
        clean, report = check("我没有掉一滴眼泪[S%d]。" % n, "葬礼那天你哭了吗？")
        self.assertIn("没有掉一滴眼泪", clean)
        self.assertEqual(report["dropped"], [])

    def test_frame_plus_invented_tail_never_leaves_frame(self):
        text = "再大些的时候，母亲带我去看了一场烟火，那是最开心的一天。"
        clean, report = check(text, "母亲对你怎样？")
        self.assertNotIn("再大些的时候。", clean)
        self.assertNotIn("烟火", clean)
        self.assertIn(clean, {""} | {fa.first_person(line) for line in STORY})

    def test_close_retelling_with_wrong_detail_is_dropped_not_replaced(self):
        # r162: the check only judges; no story text is spliced in.
        n = idx("毛烘烘")
        text = "外婆满头银发，爱听那咿咿呀呀的戏，还常常哼给我听[S%d]。" % (n + 1)
        clean, report = check(text, "说说你外婆吧。")
        self.assertNotIn("哼给我听", clean)
        self.assertEqual(clean, "")
        self.assertEqual(report["replaced"], [])
        self.assertTrue(fa.needs_retry(report))

    def test_replacement_not_repeated(self):
        n = idx("毛烘烘")
        said = fa.first_person(STORY[n])
        clean, report = check(said + "外婆爱听戏，常哼给我听[S%d]。" % (n + 1))
        self.assertEqual(clean.count("满头银发"), 1)

    def test_fragment_guard(self):
        for bad in ("再大些的时候。", "后来夜里在实验室的屏幕前。", "她给的那份爱。"):
            self.assertTrue(fa.is_fragment(bad), bad)
        for good in ("这事不难答。", "是辜负。", "罢了。", "很遗憾。", "我没有哭。",
                     "那是很久以前的事了。"):
            self.assertFalse(fa.is_fragment(good), good)

    def test_fragment_dropped_in_strict_turn_only(self):
        clean, report = check("后来夜里在实验室的屏幕前。")
        self.assertEqual(clean, "")
        clean, _ = fa.verify("后来夜里在实验室的屏幕前。", STORY, strict=False)
        self.assertIn("屏幕前", clean)


class MatchingTests(unittest.TestCase):
    def test_true_retellings_pass(self):
        cases = [
            ("你觉得父母辜负了什么？", "他们辜负的是与外婆的约定。"),
            ("你小时候家里人怎么称呼你？", "家里唤我「阿阮」。"),
            ("离家这么多年，外婆的样子你还记得清吗？",
             "记得清的地方不多：外婆满头银发，爱听那「咿咿呀呀」的戏。"),
            ("你会想念你的父母吗？",
             "父母的葬礼上，我穿一身全黑的丧服，把头发束得很好，没有掉一滴眼泪。"),
            ("说说你的姨妈吧。", "阿尔莉丝姨妈待我比长辈更亲，会给我买点心吃。"),
        ]
        for question, answer in cases:
            clean, report = check(answer, question)
            self.assertEqual(report["dropped"], [], answer)
            self.assertEqual(clean, answer)

    def test_inventions_do_not_survive(self):
        cases = [
            ("说说你父亲吧。", "父亲爱听那咿咿呀呀的戏。", "父亲爱听"),       # swapped person
            ("说说你外婆吧。", "外婆每天傍晚带我去河边散步。", "河边"),          # added action
            ("葬礼上你哭了吗？", "在父母的葬礼上，我哭得很伤心。", "伤心"),      # polarity
            ("你辜负过谁？", "我辜负了外婆。", "辜负了外婆"),                  # wrong receiver
        ]
        for question, answer, bad in cases:
            clean, report = check(answer, question)
            self.assertNotIn(bad, clean, answer)
            self.assertTrue(report["dropped"], answer)

    def test_quote_not_in_story_is_checked(self):
        clean, _ = check("家里唤我「小梅花」。", "你小时候家里人怎么称呼你？")
        self.assertNotIn("小梅花", clean)

    def test_lead_frame_only_with_story_content(self):
        self.assertEqual(fa.strip_lead_frame("我记得的不多：外婆满头银发。"), "外婆满头银发。")
        # a frame naming a relative is content, not framing
        self.assertEqual(fa.strip_lead_frame("我记得外婆，满头银发。"), "我记得外婆，满头银发。")

    def test_targeted_polarity(self):
        line = fa._persons_story(STORY[idx("没能遵守")])
        self.assertFalse(fa._polarity_differs("他们辜负的是与外婆的约定", line))
        self.assertTrue(fa._polarity_differs("他们遵守了和外婆的约定", line))


class ReplacementGuardTests(unittest.TestCase):
    def test_called_name_kept_with_speech_verb(self):
        clean, report = check("家里叫我「阿阮」。", "小时候家里人都怎么喊你？")
        self.assertEqual(clean, "家里叫我「阿阮」。")
        self.assertEqual(report["dropped"], [])

    def test_replacement_needs_three_shared_chars_and_same_kin(self):
        # two shared characters with an unrelated sentence: dropped, not replaced
        self.assertEqual(fa.replacement("家中叫法很怪。", STORY), "")
        # names 姨妈: never replaced by a sentence about someone else
        got = fa.replacement("姨妈满头银发，爱听戏。", STORY)
        self.assertNotIn("外婆", got)

    def test_colon_frame_stripped(self):
        self.assertEqual(fa.strip_lead_frame("剩下的多半是些画面：外婆满头银发。"),
                         "外婆满头银发。")
        self.assertEqual(fa.strip_lead_frame("外婆爱听戏：咿咿呀呀。"), "外婆爱听戏：咿咿呀呀。")

    def test_paraphrase_of_story_words(self):
        clean, report = check("父母过世后的葬礼上，我没有落泪。", "那天你哭了吗？")
        self.assertEqual(report["dropped"], [])
        clean, report = check("父母的葬礼上我落了泪。", "那天你哭了吗？")
        self.assertNotIn("落了泪", clean)


class FirstPersonTests(unittest.TestCase):
    def test_relatives_words_to_her_are_not_hers(self):
        for line in STORY:
            body = line.strip()
            if body.startswith("「") and "阿阮" in body:
                self.assertEqual(fa.first_person(line), "", line)

    def test_whole_story_roles_and_kin_kept(self):
        for line in STORY:
            fp = fa.first_person(line)
            if not fp:
                continue
            self.assertEqual(fa.kin_names(fp), fa.kin_names(line), line)
            if line.strip().startswith("「"):
                continue  # her own words: speaker roles unchanged by definition
            self.assertEqual(fa.role_tuples(fp), fa.role_tuples(line, story=True), line)

    def test_ownership_subject_kept(self):
        for line in STORY:
            fp = fa.first_person(line)
            for key in ("的葬礼", "的约定"):
                if key in line and fp:
                    owner = line[:line.index(key)][-2:]
                    self.assertIn(owner + key, fp, line)

    def test_her_quoted_words_lose_marks(self):
        line = STORY[idx("没能履行保护")]
        self.assertTrue(fa.first_person(line).startswith("我也没能履行"))
        aunt = STORY[idx("姨妈比起长辈")]
        self.assertIn("她的爱是最好的", fa.first_person(aunt))  # 她 = aunt, kept

    def test_restore_pronoun_on_whole_story(self):
        for line in STORY:
            fp = fa.first_person(line)
            if fp and fp.startswith(("她", "他")):
                got = fa.restore_pronoun(fp, [line], "", "")
                self.assertEqual(fa.role_tuples(got) == fa.role_tuples(fp)
                                 or bool(fa.kin_names(got)), True, line)


def review_fake(flags, prompts):
    def fake(cfg, payload, timeout=60):
        prompts.append(payload["messages"][-1]["content"])
        if "角色一致性" in payload["messages"][0]["content"]:
            return {"message": {"content": json.dumps(dict(CLEAN, **flags),
                                                      ensure_ascii=False)}}
        return {"message": {"content": "改写版。"}}
    return fake


class ReviewFamilyTests(unittest.TestCase):
    ANSWER = "我常常犯错，也常被原谅。那时家里的爱分得并不公平。如今我更看重实验室里的结果。"
    QUOTE = "那时家里的爱分得并不公平。"
    LINES = STORY[3:6]

    def run_review(self, flags, answer=None, lines=LINES):
        prompts = []
        with patch.object(agent, "model_chat", review_fake(flags, prompts)):
            got, log = quiet(agent.apply_persona_review, CFG, "小时候家里人对你怎么样？",
                             answer or self.ANSWER, history=[], turn_kind="family",
                             anchor_lines=lines)
        return got, log, prompts

    def test_hit_drops_whole_sentence(self):
        got, log, prompts = self.run_review({"family_unsupported": True,
                                             "family_quote": self.QUOTE})
        self.assertNotIn("并不公平", got)
        self.assertIn("常被原谅", got)
        self.assertIn("[删句] 往事超原文(复核)", log)
        self.assertIn("【家人旧事原句】", prompts[0])
        self.assertIn(self.LINES[0], prompts[0])

    def test_quote_not_in_answer_keeps(self):
        got, log, _ = self.run_review({"family_unsupported": True,
                                       "family_quote": "外婆从来不笑。"})
        self.assertEqual(got, self.ANSWER)
        self.assertIn("不删", log)

    def test_empty_after_drop_falls_back(self):
        got, _, _ = self.run_review({"family_unsupported": True,
                                     "family_quote": self.QUOTE}, answer=self.QUOTE)
        self.assertEqual(got, fa.fallback_line(self.LINES))
        self.assertTrue(got)

    def test_no_lines_no_prompt_and_no_drop(self):
        prompts = []
        with patch.object(agent, "model_chat", review_fake(
                {"family_unsupported": True, "family_quote": self.QUOTE}, prompts)):
            got, _ = quiet(agent.apply_persona_review, CFG, "今天做什么？",
                           self.ANSWER, history=[], turn_kind="casual")
        self.assertEqual(got, self.ANSWER)
        self.assertNotIn("【家人旧事原句】", prompts[0])

    def test_parser_and_prompt(self):
        parsed = agent._parse_review_json('{"assistant_tone": false}')
        self.assertFalse(parsed["family_unsupported"])
        self.assertEqual(parsed["family_quote"], "")
        self.assertIn("family_unsupported", agent.PERSONA_REVIEW_SYSTEM)

    def test_drop_helper(self):
        kept, removed = fa.drop_quoted_sentence("甲乙丙丁。戊己庚辛。", "戊己庚辛")
        self.assertEqual((kept, removed), ("甲乙丙丁。", "戊己庚辛。"))
        self.assertEqual(fa.drop_quoted_sentence("甲乙丙丁。", "不在其中的话")[1], "")
        self.assertEqual(fa.drop_quoted_sentence("甲乙丙丁。", "乙丙")[1], "")


class FamilyRouteTests(unittest.TestCase):
    HIST = [{"role": "user", "content": "说说你小时候的家吧。"}]

    def test_home_with_past_cue_is_family(self):
        for q in ("童年时你家里人平时怎么喊你？", "说说你小时候的家吧。"):
            self.assertEqual(ov.offdomain_category(q, "lore"), "family", q)

    def test_home_words_without_her_past_are_not(self):
        for q in ("你家乡的天气怎么样？", "科学家小时候都怎样？", "我家里人总吵架。"):
            self.assertNotEqual(ov.offdomain_category(q, "casual"), "family", q)

    def test_lore_follow_up_right_after_family_turn(self):
        self.assertTrue(agent.family_turn("那时候他们对你严吗？", "lore", self.HIST))
        other = [{"role": "user", "content": "黑塔是谁？"}]
        self.assertFalse(agent.family_turn("她后来怎么样了？", "lore", other))
        two_back = self.HIST + [{"role": "user", "content": "黑塔是谁？"}]
        self.assertFalse(agent.family_turn("她后来怎么样了？", "lore", two_back))


class EnglishAndVoiceNoteTests(unittest.TestCase):
    def test_english_question_detected(self):
        self.assertTrue(ov.english_question("What do you grow in your lab these days?"))
        self.assertFalse(ov.english_question("“good morning”用英文怎么说？"))
        self.assertFalse(ov.english_question("你喜欢 cake 吗？"))

    def test_english_reply_to_english_question_kept(self):
        q = "Could you tell me what you are working on lately?"
        self.assertEqual(ov.format_defects("Some orchids, mostly. They are patient.", q), [])
        self.assertIn("list", ov.format_defects("1. a\n2. b\n3. c", q))

    def test_chinese_question_still_flags_english(self):
        self.assertIn("english", ov.format_defects("我在照料 plants 和 orchids。", "你在忙什么？"))

    def test_voice_note_positive_and_in_sync(self):
        self.assertEqual(agent.STANDING_VOICE_NOTE, persona_lore.STANDING_VOICE_NOTE)
        self.assertIn("直接给出她自己的", agent.STANDING_VOICE_NOTE)


if __name__ == "__main__":
    unittest.main()
