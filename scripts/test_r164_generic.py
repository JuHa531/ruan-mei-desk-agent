"""r164: generic fixes after the r163 test report (no item-specific rules).

P1 role check: 「我的父母」「我外婆」 name the relative (not her), 「父亲和母亲」
   is one joint subject, any other pair is a joint subject no single story
   person stands for; everyday synonyms (相爱/吵架) of the story's words pass.
P2 a sentence that only says she does not remember stays; a sentence that
   points back (「那是…」) at a dropped sentence goes with it.
P3 lore / false-premise family turns are re-said once too; the re-said reply
   may not narrate the retry (「那我重新说一遍。」「改正：」「…不对。」).
P4 an errand offer (「我替你看哪家合适。」) is cut from the end like other
   help-desk sign-offs.
P5 a rejected request is answered without a transport reset.

Every sample sentence is written for this test; none comes from a sealed
question, an answer sheet or an earlier failed item.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import family_anchor as fa  # noqa: E402
from test_r95_guards import quiet  # noqa: E402

STORY = fa.story_sentences(agent.RUANMEI_STORY_FILE)


def judge(text, question="说说你的家人。", strict=True):
    out, rep = fa.verify(text, STORY, strict=strict, question=question,
                         pool=None if strict else STORY,
                         quotes=STORY if strict else None)
    return out, [r for _, r in rep["dropped"]]


class RoleSubjectTests(unittest.TestCase):
    def test_possessive_and_parent_pair_pass(self):
        for text in ("我的父母爱着彼此，却也时常争执。",
                     "父亲和母亲爱着彼此，却也时常争执。",
                     "母亲与父亲是相爱的，只是常常争执。",
                     "他们很相爱，也常常吵架。"):
            for strict in (True, False):
                out, why = judge(text, "你父母感情怎样？", strict)
                self.assertEqual(out, text, (text, why))

    def test_wrong_pair_and_polarity_still_flagged(self):
        _, why = judge("外婆和母亲时常争执。", "你父母感情怎样？")
        self.assertTrue(any(r.startswith("role") for r in why), why)
        _, why = judge("父亲和母亲从不争执。", "你父母感情怎样？")
        self.assertIn("polarity", why)

    def test_joint_subject_helper(self):
        self.assertEqual(fa._joint_subjects("我的父母"), "父母")
        self.assertEqual(fa._joint_subjects("母亲和父亲"), "父母")
        self.assertEqual(fa._joint_subjects("外婆与我"), "两人同")
        self.assertEqual(fa._joint_subjects("我想起外婆"), "我想起外婆")


class UncertainAndBackrefTests(unittest.TestCase):
    def test_not_remembering_stays(self):
        for text in ("外婆如今如何，我记不清了。", "外婆的近况我不清楚。"):
            out, why = judge(text, "你外婆现在怎样？")
            self.assertEqual(out, text, why)

    def test_backref_goes_with_dropped_sentence(self):
        out, why = judge("外婆后来骑着白马去了远方。那是后来的事了，我当时并无此感。",
                         "你外婆后来怎样？")
        self.assertEqual(out, "")
        self.assertIn("orphan", why)

    def test_backref_after_kept_sentence_stays(self):
        text = "外婆满头银发，爱听戏。那是我记得最清楚的样子。"
        out, _ = judge(text, "你外婆是什么样的人？")
        self.assertEqual(out, text)


class OnlyUnknowingTests(unittest.TestCase):
    def test_not_knowing_sentences_stay_tagged_or_not(self):
        for text, q in (("父亲待我是否严厉，我没有这样的印象。", "你父亲严厉吗？"),
                        ("除此之外，她喜欢什么，我记得的不多。", "外婆喜欢什么？"),
                        ("更早的那个昵称是什么，我不记得。", "家里人怎么称呼你？"),
                        ("至于他待我如何，我答不上来。", "你父亲严厉吗？")):
            self.assertTrue(fa.only_unknowing(text, STORY, q), text)
            out, why = judge(text, q)
            self.assertEqual(out, text, why)
            out, why = judge(text.replace("。", "[S3]。"), q)
            self.assertEqual(out, text, why)

    def test_added_fact_beside_not_knowing_is_judged(self):
        for text in ("我不记得外婆哭着抱过我。", "父亲常带我去钓鱼，具体去了哪我记不清。",
                     "母亲后来原谅了我，原因我不清楚。"):
            self.assertFalse(fa.only_unknowing(text, STORY, "说说你的家人。"), text)
            out, _ = judge(text)
            self.assertEqual(out, "", text)

    def test_time_words_do_not_fail_a_retelling(self):
        text = "后来，我把从前的昵称抹去了，又将名字从父母二人的姓氏中各取一字。"
        out, why = judge(text, "你为什么改名字？")
        self.assertEqual(out, text, why)


    def test_memory_frame_does_not_fail_a_retelling(self):
        for text in ("父亲留在我记忆里的，是一双很大、毛烘烘的皮靴。",
                     "父亲留给我的印象，是一双很大、毛烘烘的皮靴。"):
            out, why = judge(text, "你父亲严厉吗？")
            self.assertEqual(out, text, why)
        out, _ = judge("父亲留在我记忆里的，是他常常抱着我唱歌。", "你父亲严厉吗？")
        self.assertEqual(out, "")


class EnvLimitTests(unittest.TestCase):
    def test_live_data_claim_is_env_limit(self):
        self.assertTrue(agent.has_env_limit("手边没有能实时核对的口碑数据，随便推荐反而误事。"))
        self.assertTrue(agent.has_env_limit("我手头没有实时的行情。"))
        self.assertFalse(agent.has_env_limit("我手头没有现成的答案，但可以想。"))


class ResayTests(unittest.TestCase):
    GOOD = "父母彼此相爱，却也时常争执。"
    BAD = "外婆常常牵着我去河边散步。"

    def test_false_premise_route_resays_once(self):
        step, log = quiet(agent.settle_family_anchor, self.GOOD + self.BAD,
                          "你外婆是不是很严厉？", "false_premise", STORY[2:6], [], False)
        self.assertEqual(step["action"], "retry")
        self.assertIn("不要说「重新说」", step["note"])

    def test_resay_echo_removed_before_judging(self):
        step, _ = quiet(agent.settle_family_anchor, "那我重新说一遍。" + self.GOOD,
                        "说说你的家人吧。", "family", STORY[2:6], None, True)
        self.assertEqual(step["text"], self.GOOD)

    def test_strip_retry_echo(self):
        cases = {"那我重新说一遍。外婆爱听戏。": "外婆爱听戏。",
                 "改正：外婆爱听戏。": "外婆爱听戏。",
                 "再以外婆…不对。外婆爱听戏。": "外婆爱听戏。",
                 "外婆爱听戏，这一点我记得。": "外婆爱听戏，这一点我记得。"}
        for src, want in cases.items():
            self.assertEqual(quiet(agent.strip_retry_echo, src, "外婆喜欢什么？")[0], want)

    def test_resay_arguing_with_check_removed(self):
        src = "我只是把措辞换了，意思没有变。母亲是科学家。"
        self.assertEqual(quiet(agent.strip_retry_echo, src, "你母亲呢？")[0], "母亲是科学家。")
        src = "原句里没有父亲严厉的那一面。我记得他的皮靴很大。"
        self.assertEqual(quiet(agent.strip_retry_echo, src, "你父亲严厉吗？")[0],
                         "我记得他的皮靴很大。")
        src = "那些旧事里，我最记得冰川。"
        self.assertEqual(quiet(agent.strip_retry_echo, src, "你母亲呢？")[0], src)

    def test_user_asked_to_repeat_keeps_text(self):
        src = "那我重新说一遍。外婆爱听戏。"
        self.assertEqual(quiet(agent.strip_retry_echo, src, "你能重新说一遍吗？")[0], src)


class ErrandOfferTests(unittest.TestCase):
    def test_tail_offer_cut(self):
        for src, want in (("这几家各有所长，看你更看重什么。我替你看哪家合适。",
                           "这几家各有所长，看你更看重什么。"),
                          ("先把简历理清。要不要我帮你查查那家公司？", "先把简历理清。")):
            self.assertEqual(quiet(agent.strip_assistant_closers, src)[0], want)

    def test_non_tail_and_single_kept(self):
        src = "我帮你看看这段代码。问题在第三行。"
        self.assertEqual(quiet(agent.strip_assistant_closers, src)[0], src)
        one = "我替你看哪家合适。"
        self.assertEqual(quiet(agent.strip_assistant_closers, one)[0], one)


if __name__ == "__main__":
    unittest.main()
