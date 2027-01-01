"""r149: family-past answers anchored to numbered story sentences and checked
locally (P1), fact-free family exemplars (P2), lecture check with the science
exemplar on unclassified chat (P3), and the short-comfort regeneration and
evidence noun tail (P4).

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
    import family_anchor as fa  # noqa: E402
    import offdomain_voice as ov  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def line_no(lines, needle):
    for index, line in enumerate(lines):
        if needle in line:
            return index + 1
    raise AssertionError("no story line with %s" % needle)


class StoryLinesTest(unittest.TestCase):
    def test_quoted_speech_kept_whole(self):
        joined = [line for line in STORY if "外婆的约定" in line]
        self.assertTrue(joined)
        self.assertTrue(joined[0].startswith("「是辜负。"))

    def test_story_questions_not_selected(self):
        lines = fa.select_lines("你外婆是个怎样的人？", STORY)
        # r167: only related sentences, no padding to LINES_MIN.
        self.assertGreaterEqual(len(lines), 1)
        self.assertLessEqual(len(lines), fa.LINES_MAX)
        self.assertFalse(any(line.rstrip("」").endswith("？") for line in lines))
        self.assertTrue(any("外婆" in line for line in lines))

    def test_scene_continuation_selected(self):
        lines = fa.select_lines("你父母的葬礼那天哭了没有？", STORY)
        self.assertTrue(any("葬礼" in line for line in lines))
        self.assertTrue(any("眼泪" in line for line in lines))

    def test_anchor_note_numbers_lines(self):
        lines = fa.select_lines("你姨妈待你怎样？", STORY)
        note = fa.anchor_note(lines)
        self.assertIn("S1：", note)
        self.assertIn("[S2]", note)
        self.assertEqual(fa.anchor_note([]), "")


class SentenceCheckTest(unittest.TestCase):
    def check(self, sentence):
        return fa._sentence_pass(sentence, STORY)

    def test_faithful_retelling_passes(self):
        self.assertEqual(self.check("我常常犯错，也常被原谅。"), "")
        self.assertEqual(self.check("我没有掉一滴眼泪。"), "")
        self.assertEqual(self.check("他们没能遵守和外婆的约定，是辜负。"), "")

    def test_added_doer_on_passive(self):
        self.assertTrue(self.check("姨妈常常原谅我。"))
        self.assertTrue(self.check("我做错了事，总是被母亲原谅。"))

    def test_added_action(self):
        self.assertTrue(self.check("我常陪外婆坐着听戏。"))
        self.assertTrue(self.check("父亲会牵着我的手去看戏。"))

    def test_added_feeling(self):
        self.assertTrue(self.check("外婆爱听戏，我听着也很开心。"))

    def test_swapped_roles(self):
        self.assertTrue(self.check("父母辜负了我。"))
        self.assertTrue(self.check("我辜负了外婆。"))

    def test_polarity_and_unknown(self):
        self.assertTrue(self.check("那天我掉了眼泪。"))
        self.assertTrue(self.check("外婆的目光一直注视着我，我后来才明白。"))

    def test_unrelated_kin_claim(self):
        self.assertTrue(self.check("母亲说她很想念我。"))


class VerifyTest(unittest.TestCase):
    def setUp(self):
        # r207: these tests check verify(), not selection; the line set is
        # fixed (selection no longer pads an open question with the line
        # after a relative's line).
        picked = [line for line in STORY if any(
            key in line for key in ("最初的启蒙", "家人们齐聚", "时常争执", "常被原谅"))]
        self.lines = fa.AnchorSelection(picked)
        self.n_err = line_no(self.lines, "常被原谅")

    def test_tags_stripped_and_kept(self):
        text = "说起来不复杂。我常常犯错，也常被原谅[S%d]。" % self.n_err
        clean, report = fa.verify(text, self.lines, question="你小时候家里人对你怎么样？")
        self.assertNotIn("[S", clean)
        self.assertIn("常被原谅", clean)
        self.assertEqual(report["kept"], 1)

    def test_tagged_but_unsupported_dropped(self):
        text = "我常常犯错，姨妈总是原谅我[S%d]。" % self.n_err
        clean, report = fa.verify(text, self.lines)
        self.assertNotIn("姨妈", clean)
        self.assertTrue(report["dropped"])

    def test_untagged_family_tail_dropped(self):
        text = ("我常常犯错，也常被原谅[S%d]。外公那时总在院子里修收音机。"
                % self.n_err)
        clean, report = fa.verify(text, self.lines)
        self.assertNotIn("外公", clean)
        self.assertEqual(report["kept"], 1)

    def test_only_one_attitude_sentence(self):
        text = ("这事不难答。我常常犯错，也常被原谅[S%d]。旧事就是这样。说多了也无益。"
                % self.n_err)
        clean, report = fa.verify(text, self.lines)
        self.assertIn("这事不难答", clean)
        self.assertNotIn("说多了也无益", clean)

    def test_decline_kept(self):
        clean, report = fa.verify("外婆那天说了什么，我不记得了。", self.lines,
                                  question="外婆那天说了什么？")
        self.assertIn("不记得", clean)
        self.assertFalse(fa.needs_retry(report))

    def test_user_family_sentence_not_checked(self):
        clean, _ = fa.verify("你母亲一定很在意你。", self.lines, strict=False)
        self.assertIn("你母亲", clean)

    def test_retry_and_fallback(self):
        clean, report = fa.verify("外公常常带我去河边钓鱼。", self.lines)
        self.assertTrue(fa.needs_retry(report))
        self.assertIn("外公", fa.retry_note(report))
        fallback = fa.fallback_line(self.lines)
        self.assertTrue(fallback)
        self.assertEqual(quiet(fa._sentence_pass, fallback, self.lines), "")
        self.assertNotRegex(fallback, r"少女|小女孩")


class SalvageTest(unittest.TestCase):
    def setUp(self):
        self.lines = list(STORY)  # the check, not the selection, is under test
        self.n_aunt = line_no(self.lines, "姨妈")
        self.n_err = line_no(self.lines, "常被原谅")

    def test_tag_after_stop_moves_back(self):
        self.assertEqual(fa.move_tags("皮靴很大。[S1] 下一句[S2]。"), "皮靴很大[S1]。 下一句[S2]。")

    def test_bad_tail_clause_dropped_good_head_kept(self):
        text = "我常常犯错，也常被原谅[S%d]，这份偏心只落在她一个人身上。" % self.n_err
        clean, report = fa.verify(text, self.lines)
        # r157 P2: no leading-clause salvage; replaced by a whole story
        # sentence or dropped whole.
        self.assertNotIn("偏心", clean)
        self.assertEqual(len(report["dropped"]), 1)
        allowed = {""} | {fa.first_person(line) for line in self.lines}
        self.assertIn(clean, allowed)

    def test_pronoun_sentence_checked(self):
        clean, report = fa.verify("那份偏心，在她那里最重。", self.lines)
        self.assertNotIn("偏心", clean)

    def test_dangling_pronoun_named(self):
        text = "她会给我买点心吃[S%d]。" % self.n_aunt
        clean, _ = fa.verify(text, self.lines, question="小时候谁对你好？")
        self.assertTrue(clean.startswith("阿尔莉丝姨妈"), clean)

    def test_question_words_not_new_content(self):
        clean, _ = fa.verify("阿尔莉丝姨妈最宠我。", self.lines, question="家里谁最宠你？")
        self.assertIn("最宠我", clean)
        clean, _ = fa.verify("外婆常陪我听戏。", self.lines, question="外婆常陪你听戏吗？")
        self.assertNotIn("陪", clean)


class SupplementTest(unittest.TestCase):
    def test_thin_reply_gets_closest_unsaid_line(self):
        lines = fa.select_lines("说说你母亲吧。", STORY)
        extra = fa.supplement_line(lines, "说说你母亲吧。", "我母亲是科学家。")
        self.assertIn("母亲", extra)
        self.assertNotRegex(extra, r"少女|小女孩")
        self.assertEqual(fa._sentence_pass(extra, STORY), "")
        self.assertTrue(fa.thin("我母亲是科学家。"))
        self.assertFalse(fa.thin("我母亲是科学家，再大些时候她便严苛要求我，一步一步走在冰川上。"))

    def test_said_line_not_repeated(self):
        lines = [line for line in STORY if "皮靴" in line]
        said = fa.first_person(lines[0])
        self.assertEqual(fa.supplement_line(lines, "你父亲呢？", said), "")


class FamilyTurnTest(unittest.TestCase):
    def test_direct_and_follow_up(self):
        self.assertTrue(agent.family_turn("你外婆喜欢什么？", "casual"))
        history = [{"role": "user", "content": "你外婆喜欢什么？"},
                   {"role": "assistant", "content": "她爱听戏。"},
                   {"role": "user", "content": "那她后来呢？"}]
        self.assertTrue(agent.family_turn("那她后来呢？", "casual", history))
        self.assertFalse(agent.family_turn("那她后来呢？", "casual", []))

    def test_skips(self):
        self.assertFalse(agent.family_turn("我妈妈今天骂我了", "emotional"))
        # r150: false-premise turns are anchored too (lenient check).
        self.assertTrue(agent.family_turn("你外婆也在天才俱乐部吗", "false_premise"))
        self.assertFalse(agent.family_turn("帮我整理文件", "computer_task"))
        # r157: a lore-routed follow-up right after a family turn is anchored;
        # one after a lore question is not.
        self.assertTrue(agent.family_turn("那她后来呢？", "lore",
                                          [{"role": "user", "content": "你外婆喜欢什么？"}]))
        self.assertFalse(agent.family_turn("那她后来呢？", "lore",
                                           [{"role": "user", "content": "黑塔喜欢什么？"}]))

    def test_lore_family_question_lenient(self):
        self.assertTrue(agent.family_turn("你小时候家里谁最疼你？", "lore"))
        lines = fa.select_lines("你小时候家里谁最疼你？", STORY)
        card = "她在温室里养过一株会发光的苔藓，母亲替它取了名字。"
        clean, report = fa.verify("这是闲话。母亲替那株苔藓取了名字。我不打算多讲。",
                                  lines, strict=False, pool=STORY + [card])
        self.assertIn("母亲替那株苔藓取了名字", clean)
        self.assertIn("我不打算多讲", clean)

    def test_system_note_on_family_turn(self):
        system = quiet(agent.compose_chat_system, [{"role": "user", "content": "你姨妈对你好吗？"}],
                       "你姨妈对你好吗？", character_memory="", turn_kind="casual")
        self.assertIn("【旧事原句】", system)
        system = quiet(agent.compose_chat_system, [{"role": "user", "content": "今天好热"}],
                       "今天好热", character_memory="", turn_kind="casual")
        self.assertNotIn("【旧事原句】", system)

    def test_final_invariants_strip_tags(self):
        out = quiet(agent.final_invariants, "我常常犯错，也常被原谅[S3]。", "你小时候乖吗？",
                    [], None, True, "casual")
        self.assertNotIn("[S3]", out)


class ExemplarTest(unittest.TestCase):
    def test_family_usage_points_to_lines(self):
        note = ov.exemplar_note("你父亲是个怎样的人？", "casual")
        self.assertIn("【旧事原句】", note)


class LectureTest(unittest.TestCase):
    LECTURE = ("这个问题可以这样看。潮汐是一种由于月球引力造成的海面周期性涨落，"
               "地球自转使得各地依次经过引力较强的位置，因此会形成一天两次的涨潮和落潮，"
               "太阳的引力也会产生类似的作用，两者叠加的结果决定了大潮和小潮的差别，"
               "海岸的形状通常还会让涨落的幅度变得更大或更小。")

    def test_exposition_hits(self):
        self.assertTrue(ov.exposition_body(self.LECTURE))
        self.assertIn("lecture", ov.lecture_defects(self.LECTURE, ""))

    def test_short_chat_not_hit(self):
        chat = "今天下雨了，我倒是喜欢这种天气。你出门记得带伞，路上慢些。"
        self.assertFalse(ov.exposition_body(chat))
        self.assertNotIn("lecture", ov.lecture_defects(chat, "", unclassified_chat=True))

    def test_talking_reply_not_hit(self):
        talk = ("我觉得这件事不必想得太复杂。你先睡一觉，明天醒来再看，"
                "你会发现很多事情由于隔了一夜，变得没那么要紧；我从前也常这样，"
                "你若还是放不下，就把它写下来给我看，我们一起想想它到底卡在哪里，"
                "总比你一个人在夜里反复琢磨要好得多，你说是不是。")
        self.assertFalse(ov.exposition_body(talk))

    def test_exemplar_only_for_unclassified(self):
        self.assertIn("阮·梅：", ov.lecture_exemplar_note(["lecture"], ""))
        self.assertEqual(ov.lecture_exemplar_note(["lecture"], "science"), "")
        self.assertEqual(ov.lecture_exemplar_note(["english"], ""), "")


class ShortComfortTest(unittest.TestCase):
    def test_regenerates_once(self):
        calls = []

        def rewrite(before, after, problem):
            calls.append(problem)
            return "被当众说两句，难受是真的。那几句话落在你身上，不等于落在你的全部上。今晚先把它放下，明天再看值不值得记着。"
        out = quiet(agent.regenerate_short_comfort, "你指的是刚才哪一句？我在听。", "我在听。",
                    "今天被骂了好难过", "emotional", rewrite)
        self.assertEqual(calls, ["情绪回应过短"])
        self.assertIn("难受", out)

    def test_bad_regeneration_kept_out(self):
        out = quiet(agent.regenerate_short_comfort, "你指的是刚才哪一句？我在听。", "我在听。",
                    "今天好难过", "emotional", lambda *a: "我在听。")
        self.assertEqual(out, "我在听。")

    def test_not_comfort_or_long_enough(self):
        def boom(*a):
            raise AssertionError("must not call")
        self.assertEqual(agent.regenerate_short_comfort("长一些的原文。", "好。", "帮我查个词",
                                                        "casual", boom), "好。")
        long_after = "难过的时候先别急着下结论，把今天放一放，明天再看。"
        self.assertEqual(agent.regenerate_short_comfort("x" + long_after, long_after,
                                                        "好难过", "emotional", boom), long_after)


class NounTailTest(unittest.TestCase):
    CARDS = [{"text": "她在一间旧温室里培育过一种会发光的苔藓。温室尽头的玻璃穹顶。"}]

    def test_card_noun_tail_removed(self):
        text = "那间温室我很熟，苔藓在夜里会亮，我常去看它们长得怎样。温室尽头的玻璃穹顶。"
        out = quiet(agent.strip_card_noun_tail, text, "那间温室怎么样？", self.CARDS)
        self.assertTrue(out.endswith("怎样。"))

    def test_predicate_sentence_kept(self):
        text = "那间温室我很熟，苔藓在夜里会亮，我常去看它们长得怎样。它在温室尽头。"
        self.assertEqual(quiet(agent.strip_card_noun_tail, text, "", self.CARDS), text)

    def test_short_name_and_no_cards_kept(self):
        text = "那间温室我很熟，苔藓在夜里会亮，我常去看它们长得怎样。玻璃穹顶。"
        self.assertEqual(quiet(agent.strip_card_noun_tail, text, "", self.CARDS), text)
        text2 = "那间温室我很熟，苔藓在夜里会亮，我常去看。温室尽头的玻璃穹顶。"
        self.assertEqual(quiet(agent.strip_card_noun_tail, text2, "", []), text2)


if __name__ == "__main__":
    unittest.main()
