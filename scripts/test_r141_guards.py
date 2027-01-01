"""r141: evidence retrieval no longer depends on the router, the shape check
covers unclassified chat and code, a foreign-language category, and family
answers checked against her story text.

Every input is written for this file; none comes from a sealed question set
or an earlier failed answer.
"""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
import offdomain_voice as ov  # noqa: E402
import persona_retrieval as pr  # noqa: E402

CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}

OWN_PAST = ["你小时候是不是挺孤单的？", "你家里人当初支持你做研究吗",
            "听说你小时候常一个人待着，真的假的", "你后来还回过老家吗",
            "你爸妈是做什么的来着", "你小时候喜欢看戏吗"]
PLAIN_CHAT = ["今天天气不错啊", "晚饭吃什么好呢", "我今天上班好累",
              "你喜欢吃辣吗", "阮梅，帮我想想周末去哪", "最近睡不着怎么办"]


def _compose(question, kind, about_self=False):
    cards = []
    with contextlib.redirect_stdout(io.StringIO()):
        agent.compose_chat_system([{"role": "user", "content": question}], question,
                                  lore_cards=cards, turn_kind=kind,
                                  about_self=about_self)
    return cards


class RetrievalDecoupledTest(unittest.TestCase):
    def test_own_past_gets_story_cards_on_every_route(self):
        for kind in ("casual", "emotional", "false_premise", "lore", ""):
            for question in OWN_PAST:
                cards = _compose(question, kind, about_self=True)
                self.assertGreaterEqual(len(cards), 1, (kind, question))
                self.assertTrue(any(c.get("kind") == "story_para" for c in cards),
                                (kind, question))

    def test_plain_chat_gets_no_cards(self):
        for kind in ("casual", "emotional", "writing_request", "meta_ooc"):
            for question in PLAIN_CHAT:
                self.assertEqual(_compose(question, kind), [], (kind, question))

    def test_own_past_detector(self):
        for question in OWN_PAST:
            self.assertTrue(pr.asks_about_own_past(question), question)
        for question in ("我小时候很怕黑", "你刚才说的那个方法我试了",
                         "后来我还是辞职了，你觉得对吗", "你能帮我写个排序函数吗"):
            self.assertFalse(pr.asks_about_own_past(question), question)

    def test_chat_turn_keeps_cards_rules(self):
        card = [{"id": "x", "kind": "story_para", "text": "t"}]
        self.assertTrue(agent.chat_turn_keeps_cards("你小时候住在哪", card))
        self.assertFalse(agent.chat_turn_keeps_cards("今天好冷", card))
        self.assertFalse(agent.chat_turn_keeps_cards("你小时候住在哪", []))

    def test_own_name_is_not_an_entity(self):
        self.assertEqual(pr.names_official_entity("阮梅，今天好冷"), [])

    def test_false_premise_about_self_forces_story(self):
        story = pr.retrieve_own_story("你是不是从小就讨厌学习？", force=True)
        self.assertTrue(story)
        self.assertTrue(all(c.get("kind") == "story_para" for c in story))


ENTRY_ANSWERS = [
    "腌萝卜是一种常见的家常小菜，通常用白萝卜切条后加盐杀水，再拌入糖醋，冷藏一夜就能吃，口感脆爽，适合配粥，也可以加一点辣椒丝提味。",
    "先把被套翻过来，把两个里角塞进被芯的两个角，抓住角一抖，再翻回正面，最后把拉链拉上，四个角都捏一捏让被芯铺平，整张就平整了。",
    "首先准备好针线和顶针，把线穿进针眼打一个结，然后从布的背面往上穿，针脚保持均匀，最后在背面打结收尾，剪掉多余的线头就好。",
    "盆栽绿萝属于天南星科植物，主要靠气根吸收水分，一般一周浇一次水即可，夏季可以适当增加，冬季减少，放在散射光的地方长得最好。",
    "材料只要面粉、鸡蛋和牛奶，按两比一比一调成糊，平底锅刷一层油，小火摊开，表面起泡后翻面，两面金黄就能出锅了，卷上果酱就好吃。",
]
FINE_ANSWERS = [
    "九点才收工，还要听一句嫌慢；换谁都会觉得堵。速度常常不只看一个人，流程和临时插进来的事都会拖住进度，你今晚先把这口气放下。",
    "十几年的陪伴忽然停下，屋子安静得刺耳。不必急着填满这份安静，也不必逼自己马上平静下来。你记得它睡着的样子，就先留着那一点。",
    "热水冲一冲肩颈，把手机放到够不着的地方，然后躺着什么都不做二十分钟。你今晚力气已经用完了，安静地歇着，就是最省力的放松。",
    "三次理由都不一样，说明他自己也没有定下标准。这比报告本身更难办。不必急着改第四遍，先看看那三次里有没有哪一处是他反复提到的。",
    "缝扣子这种事，耐心比手巧要紧。线对折穿针，从背面起针，十字走四五个来回，最后在扣子底下绕几圈再打结，就不容易松了。",
]


class UnclassifiedShapeTest(unittest.TestCase):
    def test_entry_openers_flagged(self):
        for text in ENTRY_ANSWERS:
            self.assertIn("no_stance", ov.lecture_defects(text, "", unclassified_chat=True),
                          text[:12])

    def test_fine_openers_pass(self):
        for text in FINE_ANSWERS:
            self.assertNotIn("no_stance", ov.lecture_defects(text, "", unclassified_chat=True),
                             text[:12])

    def test_unclassified_needs_flag(self):
        self.assertEqual(ov.lecture_defects(ENTRY_ANSWERS[0], ""), [])

    def test_exemplars_pass_all_checks(self):
        for category, block in ov.load_exemplars().items():
            for item in block.get("exemplars") or []:
                found = ov.offdomain_category(item["user"], "casual")
                self.assertEqual(found, category, item["user"])
                defects = (ov.format_defects(item["reply"], item["user"], category=found)
                           + ov.lecture_defects(item["reply"], found, unclassified_chat=True))
                self.assertEqual(defects, [], (category, item["user"][:12]))

    def test_code_prose_lecture_checked(self):
        reply = ("首先要明白，列表推导式本质上就是循环。此外，它比普通循环更简洁。总之，"
                 "多写几次就熟了，下面是一个把数字平方的例子，照着改就能用在你自己的数据上。\n"
                 "```python\nsquares = [n * n for n in range(5)]\n```")
        self.assertIn("lecture", ov.lecture_defects(reply, "code"))

    def test_code_prose_english_checked(self):
        reply = ("这个不难，用 dictionary 存起来就行：\n```python\nd = {}\n```\n"
                 "你先跑一遍看看。")
        self.assertIn("english", ov.format_defects(reply, "帮我写个统计词频的函数",
                                                   category="code"))


class ForeignRequestTest(unittest.TestCase):
    def test_category(self):
        for question in ("「路上小心」用英语怎么说", "把这句翻译成英文：明天见",
                         "教我两句日语的问候", "能用英文回答我吗"):
            self.assertEqual(ov.offdomain_category(question, "casual"), "foreign", question)
        self.assertEqual(ov.offdomain_category("你会说英语吗", "casual"), "")
        self.assertEqual(ov.offdomain_category("用英文写个排序函数", "casual"), "code")

    def test_quoted_foreign_allowed(self):
        reply = "这句话不难，说出口才要紧。可以讲：“Take care on your way.” 语气放轻就好。"
        self.assertEqual(ov.format_defects(reply, "「路上小心」用英语怎么说",
                                           category="foreign"), [])

    def test_whole_english_flagged(self):
        reply = "Sure! Take care on your way, and see you tomorrow. Have a nice evening."
        self.assertEqual(ov.format_defects(reply, "用英文说几句告别的话",
                                           category="foreign"), ["foreign_body"])

    def test_unquoted_english_flagged(self):
        reply = "这句话要 polite 一点：“Take care.” 说完就好。"
        self.assertIn("english", ov.format_defects(reply, "用英语怎么说",
                                                   category="foreign"))

    def test_rewrite_note_for_foreign(self):
        note = ov.format_rewrite_note(["foreign_body"], "foreign")
        self.assertIn("引号", note)
        self.assertIn("中文", note)


class StockOpenerAndFocusTest(unittest.TestCase):
    def test_stock_openers_flagged(self):
        for text in ("这个问题无法一概而论。要看你图的是什么，若只是想换个环境，未必非要读书，先把方向想清楚再说。",
                     "这是个好问题。猫不吃饭的原因很多，先看它精神好不好，再看最近有没有换粮，换了就慢慢掺着喂。",
                     "因人而异吧。有人早起精神好，有人夜里效率高，你先记一周自己什么时候最清醒，再把要紧的事放进去。"):
            self.assertIn("stock_opener", ov.lecture_defects(text, "", unclassified_chat=True))

    def test_plain_openers_not_stock(self):
        for text in FINE_ANSWERS:
            self.assertNotIn("stock_opener", ov.lecture_defects(text, "", unclassified_chat=True))

    def test_long_quoted_foreign_allowed(self):
        reply = ("夜深了，该歇息了。你要的那句是：“Good night. Let the quiet settle around you, "
                 "and let the day end where it is. Sleep well.” 睡吧。")
        self.assertEqual(ov.format_defects(reply, "能不能用英文跟我说句晚安",
                                           category="foreign"), [])

    def test_quoted_only_reply_is_foreign_body(self):
        self.assertEqual(ov.format_defects("“Good night, sleep well.”", "用英文说晚安",
                                           category="foreign"), ["foreign_body"])

    def test_own_past_focus_note(self):
        with contextlib.redirect_stdout(io.StringIO()):
            own = agent.compose_chat_system([], "你小时候是不是挺孤单的？", turn_kind="casual")
            chat = agent.compose_chat_system([], "今天天气不错啊", turn_kind="casual")
        self.assertIn("【只答所问】", own)
        self.assertNotIn("【只答所问】", chat)


class FamilyStoryCheckTest(unittest.TestCase):
    def test_invented_family_flagged(self):
        for text in ("母亲其实很后悔当年没能多陪我，她常常一个人偷偷掉眼泪。",
                     "父亲每个周末都会带我去海边捡贝壳。",
                     "阿尔莉丝姨妈对我很严厉，总是逼我背书。",
                     "父母离开那天下着大雨，外婆抱着我哭了一整夜。"):
            self.assertTrue(agent.unsupported_family_sentences(text), text)

    def test_attested_family_passes(self):
        for text in ("阿尔莉丝姨妈待我比别的长辈更亲，常给我买点心。",
                     "母亲科考回来，我会咬一小口糕点，她的研究里总有香气。",
                     "名字是从父母二人的姓氏里各取一个字。",
                     "你父母最近身体还好吗？"):
            self.assertEqual(agent.unsupported_family_sentences(text), [], text)

    def test_family_exemplars_pass(self):
        for item in ov.load_exemplars()["family"]["exemplars"]:
            self.assertEqual(agent.unsupported_family_sentences(item["reply"]), [])
            self.assertEqual(agent.filled_unknown_sentences(item["reply"]), [])

    def test_filled_unknown(self):
        self.assertTrue(agent.filled_unknown_sentences("我向祂发问，问的是：生命的意义何在。"))
        self.assertTrue(agent.filled_unknown_sentences("我向祂问的是生命为何会有尽头。"))
        for text in ("无人知晓我向祂问了什么。", "我问过祂一些事，至于问了什么，不必再提。",
                     "那之后我对研究更沉浸了。", "你想知道我向祂问了什么？"):
            self.assertEqual(agent.filled_unknown_sentences(text), [], text)

    def test_review_rewrites_invented_family(self):
        calls = []
        fixed = "阿尔莉丝姨妈待我比别的长辈更亲，会给我买点心。"

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
            return {"message": {"content": fixed}}

        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(CFG, "你和阿尔莉丝姨妈亲吗？",
                                             "阿尔莉丝姨妈对我很严厉，总是逼我背书。",
                                             turn_kind="casual")
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("旧事里找不到对应说法", calls[1]["messages"][-1]["content"])
        self.assertEqual(out, fixed)


if __name__ == "__main__":
    unittest.main()
