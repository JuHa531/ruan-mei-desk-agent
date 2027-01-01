"""r193 编写：攻略类问法归类、往事草稿尾句拼接检查、实用类示范（通用，不针对题目）。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import offdomain_voice as ov  # noqa: E402
import voice_stage as vs  # noqa: E402

STORY = ("小时候我是个淡然的小女孩，常常犯错，也常被原谅。"
         "再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"
         "我至今仍在问：「星神」是种怎样的存在？那亦是一种生命吗？")


class HowtoWordingTest(unittest.TestCase):
    def test_preparation_and_start_wording_is_howto(self):
        for q in ("第一次养猫要准备些什么？", "去露营该带些什么？", "想学做饭，该从哪儿开始？",
                  "想学吉他怎么入门？", "出差前要备齐哪些东西？",
                  "第一次做红烧肉，有什么要注意的？"):
            self.assertEqual(ov.offdomain_category(q, "casual"), "howto", q)

    def test_plain_chat_is_not_howto(self):
        for q in ("你今天准备做什么？", "你准备好了吗？", "你小时候带过什么玩具吗？",
                  "你喜欢什么花？"):
            self.assertNotEqual(ov.offdomain_category(q, "casual"), "howto", q)


class TailSpliceTest(unittest.TestCase):
    def test_unrelated_copied_tail_is_flagged(self):
        draft = "不爱哭。小时候我是个淡然的小女孩，常常犯错，也常被原谅。" \
                "再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"
        hits = vs.draft_spliced("你小时候爱哭吗？", draft, STORY, tail_only=True,
                                check_number=False)
        self.assertEqual([h[0] for h in hits], ["copy"])
        self.assertIn("冰川星球", hits[0][1])

    def test_tail_walks_back_over_split_question(self):
        draft = "母亲是科学家，对我很严苛。我至今仍在问：「星神」是种怎样的存在？那亦是一种生命吗？"
        hits = vs.draft_spliced("你母亲是个怎样的人？", draft, STORY, tail_only=True)
        self.assertEqual(len(hits), 2)

    def test_related_tail_and_middle_sentences_are_kept(self):
        # the unrelated copied sentence is in the middle: tail_only leaves it
        draft = "管得紧。再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。" \
                "那几年母亲一直管得紧。"
        self.assertEqual(vs.draft_spliced("母亲那几年管得紧吗？", draft, STORY,
                                          tail_only=True), [])

    def test_vague_words_do_not_make_a_tail_relevant(self):
        # 「时候」 is shared with the question but says nothing about crying
        draft = "不爱哭。再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"
        self.assertTrue(vs.draft_spliced("你小时候爱哭吗？", draft, STORY, tail_only=True))

    def test_draft_without_source_copy_is_not_flagged(self):
        draft = "不爱哭。我那时性子淡，难过也多半自己消化掉。"
        self.assertEqual(vs.draft_spliced("你小时候爱哭吗？", draft, STORY, tail_only=True), [])


class DraftPromptTest(unittest.TestCase):
    def test_practical_has_more_than_one_demo(self):
        demos = vs.load_draft_demos().get("practical") or []
        self.assertGreaterEqual(len(demos), 2)
        for d in demos:
            self.assertTrue(d.get("user") and d.get("draft"))

    def test_practical_demo_is_picked_into_prompt(self):
        demos = vs.load_draft_demos()["practical"]
        seen = {d["user"] for d in demos if d["user"] in vs.draft_prompt("practical", d["user"])}
        self.assertTrue(seen)


class AgentWiringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import agent_server
        cls.a = agent_server

    def test_family_chat_turn_gets_tail_check(self):
        a = self.a
        draft = "不爱哭。小时候我是个淡然的小女孩，常常犯错，也常被原谅。" \
                "再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"
        hits = a.draft_splice_hits("你小时候爱哭吗？", draft, "casual", [],
                                   ["再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"])
        self.assertEqual([h[0] for h in hits], ["copy"])

    def test_own_past_knowledge_turn_is_not_checked(self):
        # key-point sentences of a knowledge answer must not be sent back
        draft = "不爱哭。再大些时候，母亲便严苛要求我，一步一步，一同行于巨大的冰川星球之上。"
        self.assertEqual(self.a.draft_splice_hits("你小时候爱哭吗？", draft, "lore", [], []), [])

    def test_plain_lore_turn_is_not_checked(self):
        self.assertEqual(self.a.draft_splice_hits(
            "罗浮的将军是谁？", "是景元。彦卿是他身边的云骑骁卫。", "lore", [], []), [])


if __name__ == "__main__":
    unittest.main()
