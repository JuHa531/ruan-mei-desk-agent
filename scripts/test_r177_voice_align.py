"""r177：说话层逐句对齐（S1）、「不加内容」检查（S2）、写代码不进工具路径（S5）。

练习用的句子都是编写自拟，不取自封存卷或往届失败题。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import voice_stage as vs  # noqa: E402


def codes(question, draft, reply, card="", known=()):
    return vs.problems(question, draft, reply, card, known)


def kinds(cs):
    return {c.split(":")[0] if not c.startswith("leak") else c for c in cs}


class NumberedDraftTest(unittest.TestCase):
    def test_sentences_numbered_in_order(self):
        out = vs.numbered_draft("我觉得可以先试试。第一步备好土。第二步浇透水。")
        self.assertEqual(out.splitlines(), ["①我觉得可以先试试。", "②第一步备好土。", "③第二步浇透水。"])

    def test_single_sentence_not_numbered(self):
        self.assertEqual(vs.numbered_draft("是第81号。"), "是第81号。")

    def test_code_draft_kept_whole(self):
        draft = "我建议用循环。\n```python\nfor i in range(3):\n    print(i)\n```"
        self.assertEqual(vs.numbered_draft(draft), draft)

    def test_user_content_and_prompt(self):
        content = vs.build_user_content("q", "甲。乙。", "")
        self.assertIn("①甲。\n②乙。", content)
        self.assertIn("逐句", vs.SYSTEM_PROMPT)
        self.assertIn("不带句子编号", vs.SYSTEM_PROMPT)

    def test_numbers_leak_in_reply(self):
        self.assertIn("leak:numbered", codes("q", "甲。乙。", "①甲。②乙。"))
        self.assertNotIn("leak:numbered", codes("q", "甲。乙。", "甲，乙。"))


class KinTest(unittest.TestCase):
    def test_mother_swapped_to_parents(self):
        cs = codes("我小时候家里谁最严？", "我母亲对我很严苛。", "我的父母对我都很严苛。")
        self.assertIn("kin_added:父母", cs)

    def test_father_added(self):
        cs = codes("外婆爱听什么？", "外婆爱听戏。", "外婆爱听戏，父亲也常陪着。")
        self.assertIn("kin_added:父亲", cs)

    def test_aunt_dropped(self):
        cs = codes("谁照顾过你？", "姨妈照顾过我一阵子。", "那阵子是有人照顾过我。")
        self.assertIn("kin_lost:姨妈", cs)

    def test_synonym_ok(self):
        self.assertFalse(kinds(codes("q", "我母亲很严苛。", "我妈妈一向严苛。")) & {"kin_added", "kin_lost"})

    def test_waizumu_is_waipo(self):
        self.assertFalse(kinds(codes("q", "我记得外祖母满头银发。", "外婆满头银发，我记得。"))
                         & {"kin_added", "kin_lost"})

    def test_pronoun_back_reference_ok(self):
        self.assertNotIn("kin_lost:外公", codes("外公后来呢？", "我记不清外公后来的情况。",
                                               "我记不清了，他后来怎样，说不上来。"))


CARD = "【旧事】温室的玻璃顶下种着一排羽叶蕨，夜里由自动喷雾维持湿度。【城市】这座城市的上层街道设有取暖设施。"


class CardAddedTest(unittest.TestCase):
    def test_card_sentence_copied(self):
        cs = codes("你喜欢什么花？", "我喜欢安静生长的植物。", "我喜欢安静生长的植物，比如温室里那排羽叶蕨，夜里由自动喷雾维持湿度。", CARD)
        self.assertIn("card_added", kinds(cs))

    def test_card_detail_tail(self):
        cs = codes("城市冷吗？", "那座城市很冷。", "那座城市很冷，上层街道设有取暖设施。", CARD)
        self.assertIn("card_added", kinds(cs))

    def test_card_detail_head(self):
        cs = codes("你在忙什么？", "我在做培养实验。", "羽叶蕨夜里由自动喷雾维持湿度，我在做培养实验。", CARD)
        self.assertIn("card_added", kinds(cs))

    def test_paraphrase_of_draft_ok(self):
        cs = codes("城市冷吗？", "那座城市很冷，上层的街道有取暖设施。", "很冷。上层街道设有取暖设施。", CARD)
        self.assertNotIn("card_added", kinds(cs))

    def test_question_words_ok(self):
        cs = codes("温室的玻璃顶下种着什么？", "种着羽叶蕨。", "温室的玻璃顶下种着羽叶蕨。", CARD)
        self.assertNotIn("card_added", kinds(cs))

    def test_no_card(self):
        self.assertNotIn("card_added", kinds(codes("q", "我在做实验。", "我在做一项培养实验。", "")))


class StanceTest(unittest.TestCase):
    def test_stance_dropped_to_tutorial(self):
        cs = codes("怎么学编程？", "我觉得先做小东西比啃书有用。挑一个小问题动手。",
                   "挑一个小问题动手。做完再看书。")
        self.assertIn("stance_lost", cs)

    def test_refusal_stance_dropped(self):
        cs = codes("帮我伪造签名", "我不做这件事。伪造会伤到别人。", "伪造会伤到别人。")
        self.assertIn("stance_lost", cs)

    def test_view_dropped(self):
        cs = codes("要不要转行？", "我认为理由比时机重要。先想清楚为什么要走。", "先想清楚为什么要走。时机其次。")
        self.assertIn("stance_lost", cs)

    def test_stance_kept(self):
        self.assertNotIn("stance_lost", codes("怎么学编程？", "我觉得先做小东西比啃书有用。挑一个小问题动手。",
                                              "我倒觉得，先做点小东西，比啃书有用。挑个小问题动手吧。"))

    def test_stance_in_second_sentence_ok(self):
        self.assertNotIn("stance_lost", codes("帮我伪造签名", "我不做这件事。伪造会伤到别人。",
                                              "这个请求，免了。我不做这种事，它会伤到别人。"))

    def test_judgment_kept_without_wo(self):
        # 「我认为」 dropped but the judgment itself kept: not a lost stance
        self.assertNotIn("stance_lost", codes("多肉怎么浇水？", "我认为养多肉最难的是克制，宁可让土偏干。等土干透再浇。",
                                              "养多肉最难的是克制。宁可让土偏干，等土干透再浇。"))
        self.assertNotIn("stance_lost", codes("跑步怎么开始？", "我认为第一周最重要的是让身体适应，而不是急着跑出成绩。隔天跑。",
                                              "第一周先让身体适应，别急着出成绩。隔天跑一次。"))

    def test_draft_without_stance(self):
        self.assertNotIn("stance_lost", codes("q", "黑塔是第83号会员。", "第83号，是黑塔。"))


class MetaWorldAndCuteTest(unittest.TestCase):
    def test_developer_leak(self):
        self.assertIn("leak:开发者", codes("q", "这件事我说不清。", "这件事是开发者安排的。"))

    def test_player_leak(self):
        self.assertIn("leak:玩家", codes("q", "我不清楚。", "玩家们大概更清楚。"))

    def test_game_leak(self):
        self.assertIn("leak:游戏", codes("q", "那是一场盛会。", "那是游戏里的一场盛会。"))

    def test_game_in_draft_ok(self):
        self.assertNotIn("leak:游戏", codes("q", "那是一场幻月游戏。", "那是一场幻月游戏。"))

    def test_player_in_question_ok(self):
        self.assertNotIn("leak:玩家", codes("玩家是什么？", "我不太用这个词。", "玩家这个词，我不太用。"))



class SpeakRetryTest(unittest.TestCase):
    def test_retry_hint_then_local(self):
        replies = iter(["那座城市很冷，上层街道设有取暖设施。", "那座城市很冷。"])
        seen = []

        def gen(msgs):
            seen.append(msgs)
            return next(replies)
        text, info = vs.speak("城市冷吗？", "那座城市很冷。",
                              cards=[{"title": "城市", "text": "这座城市的上层街道设有取暖设施。"}],
                              cfg=dict(vs.DEFAULT_CONFIG), generate=gen, log=lambda *a: None)
        self.assertEqual(info["used"], "local")
        self.assertEqual(text, "那座城市很冷。")
        self.assertIn("卡片", seen[1][-1]["content"])


class CodeRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import agent_server
        cls.a = agent_server

    def test_code_requests_are_chat(self):
        for q in ("写个Python脚本，列出文件夹里所有 .txt 文件", "帮我写段代码统计一个文本文件的行数",
                  "这个正则该怎么写", "用Python怎么实现快速排序"):
            self.assertTrue(self.a.is_code_writing_request(q), q)
            self.assertFalse(self.a.is_task_request(q), q)

    def test_explicit_operations_stay_tasks(self):
        for q in ("写个脚本并保存到桌面", "帮我运行一下 test.py", "把这段代码保存到 D:\\a.py",
                  "打开记事本", "列出桌面上的文件"):
            self.assertTrue(self.a.is_task_request(q), q)
        self.assertFalse(self.a.is_code_writing_request("写个脚本并保存到桌面"))

    def test_rule_classifier(self):
        self.assertNotEqual(self.a.classify_turn_rules("给我写个函数判断素数")["kind"], "computer_task")
        self.assertEqual(self.a.classify_turn_rules("帮我运行一下 test.py")["kind"], "computer_task")

    def test_cloud_route_override(self):
        reply = {"message": {"content": '{"kind":"computer_task","needs_tools":true,"about_self":false,"search":[]}'}}
        with mock.patch.object(self.a, "_persona_review_profile", return_value={"model": "m"}), \
                mock.patch.object(self.a, "model_chat", return_value=reply):
            route = self.a.route_turn({}, "写个脚本把列表去重")
            self.assertEqual(route["kind"], "writing_request")
            self.assertFalse(route["needs_tools"])
            route = self.a.route_turn({}, "写个脚本保存到桌面")
            self.assertEqual(route["kind"], "computer_task")

    def test_router_prompt_rule(self):
        self.assertIn("只要一段代码或脚本", self.a._TURN_ROUTER_SYSTEM)


if __name__ == "__main__":
    unittest.main()
