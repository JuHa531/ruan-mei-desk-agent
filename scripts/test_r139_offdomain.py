"""r139: category voice exemplars, format rewrite, 「记不清」 avoidance and the
r138 probe defects (bare lead-ins, no-card official names, microscope lens,
「黑塔她」).

Every input is written for this file; none comes from a sealed question set
or an earlier failed answer.
"""
import contextlib
import io
import json
import re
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
import persona_lore as plore  # noqa: E402
import persona_retrieval as pr  # noqa: E402

EXEMPLAR_FILE = ROOT / "data" / "persona" / "offdomain_exemplars_v1.json"
STORY_LINES = (ROOT / "data" / "阮梅角色故事.md").read_text(encoding="utf-8").splitlines()
CATEGORIES = ("code", "science", "howto", "career", "comfort", "family", "modern")
CODE_RE = re.compile(r"```.*?```", re.S)
BANNED = ("这次对话", "本次交流", "我们的聊天", "你的提问", "感谢", "希望对你有帮助",
          "如有需要", "随时找我", "对不起", "抱歉", "后悔", "原谅我", "作为一个",
          "以下是", "AI", "模型", "资料", "记录")
PLACEHOLDER_RE = re.compile(r"＿|__|XX|某某|\{|\}|【|】|\[|\]|<|>|……$")
CLEAN = {"fourth_wall": False, "assistant_tone": False, "meta_talk": False,
         "work_name_ack": False, "citation_register": False, "answers_question": True,
         "fact_mismatch": False, "user_fact_invented": False, "proper_nouns": [],
         "noun_bindings": [], "spans": []}
CFG = {"_model_profile": {"provider": "deepseek", "model": "test-model"}}


def prose(reply):
    return CODE_RE.sub("", reply)


def sentences(text):
    return [p for p in re.split(r"(?<=[。！？!?])", text.replace("\n", "")) if p.strip()]


def system(user, kind):
    msgs = [{"role": "user", "content": user}]
    with contextlib.redirect_stdout(io.StringIO()):
        return agent.compose_chat_system(msgs, user, character_memory="", turn_kind=kind)


class ExemplarFileTests(unittest.TestCase):
    data = json.loads(EXEMPLAR_FILE.read_text(encoding="utf-8"))["categories"]

    def items(self):
        for name in CATEGORIES:
            for item in self.data[name]["exemplars"]:
                yield name, item

    def test_all_categories_have_two(self):
        for name in CATEGORIES:
            self.assertGreaterEqual(len(self.data[name]["exemplars"]), 2, name)
            self.assertTrue(self.data[name]["label"])

    def test_no_placeholder_banned_or_english(self):
        for name, item in self.items():
            text = prose(item["reply"])
            self.assertFalse(PLACEHOLDER_RE.search(text), (name, text))
            self.assertFalse(re.search(r"[A-Za-z]", text), (name, text))
            for word in BANNED:
                self.assertNotIn(word, text, (name, word))
            self.assertFalse(text.startswith("亲爱的"), name)

    def test_structure_judgement_then_points_then_close(self):
        for name, item in self.items():
            parts = sentences(prose(item["reply"]))
            self.assertGreaterEqual(len(parts), 3, (name, parts))
            self.assertLessEqual(len(parts), 6, (name, parts))
            self.assertEqual(ov.format_defects(item["reply"]), [], name)

    def test_code_exemplars_have_short_code(self):
        for item in self.data["code"]["exemplars"]:
            blocks = CODE_RE.findall(item["reply"])
            self.assertEqual(len(blocks), 1)
            self.assertLessEqual(blocks[0].count("\n"), 12)
            self.assertFalse(item["reply"].startswith("```"))

    def test_family_exemplars_carry_no_story_facts(self):
        # r149 P2: family exemplars show stance only; the facts come from the
        # numbered story lines of the turn.
        story = "".join(STORY_LINES)
        for item in self.data["family"]["exemplars"]:
            reply = item["reply"]
            longest = 0
            for i in range(len(reply)):
                j = i + longest + 1
                while j <= len(reply) and reply[i:j] in story:
                    longest = j - i
                    j += 1
            self.assertLessEqual(longest, 8, reply)
            self.assertNotIn("[S", reply)


class CategoryTests(unittest.TestCase):
    def test_positive(self):
        cases = {
            ("帮我写个统计字数的脚本", "writing_request"): "code",
            ("能写段代码算平均数吗", "casual"): "code",
            ("为什么海水是咸的？", "casual"): "science",
            ("彩虹是怎么形成的", ""): "science",
            ("怎么把旧毛衣收纳好？", "casual"): "howto",
            ("这个副本有什么攻略", "casual"): "howto",
            ("简历上写什么比较好", "casual"): "career",
            ("下周面试好紧张", "emotional"): "career",
            ("我失恋了", "emotional"): "comfort",
            ("今天心情不好", "casual"): "comfort",
            ("你母亲是做什么的？", "lore"): "family",
            ("阮·梅的父母后来怎么样了", "lore"): "family",
            ("周末想去旅游", "casual"): "modern",
            ("推荐一副耳机", "casual"): "modern",
        }
        for (question, kind), want in cases.items():
            self.assertEqual(ov.offdomain_category(question, kind), want, question)

    def test_negative(self):
        # r167: meta_ooc turns now get their own exemplar (test_r167_*).
        for question, kind in (("今天天气不错。", "casual"),
                               ("你为什么研究生命？", "casual"),
                               ("黑塔是谁？", "lore"), ("帮我写一封请假信", "writing_request"),
                               ("我妈妈今天做了饭", "casual"), ("", "casual"),
                               ("打开记事本", "computer_task")):
            self.assertEqual(ov.offdomain_category(question, kind), "", question)

    def test_one_exemplar_per_prompt(self):
        for question, kind in (("帮我写个统计字数的脚本", "writing_request"),
                               ("为什么海水是咸的？", "casual"),
                               ("怎么把旧毛衣收纳好？", "casual"),
                               ("简历上写什么比较好", "casual"),
                               ("我失恋了", "emotional"),
                               ("你母亲是做什么的？", "lore"),
                               ("推荐一副耳机", "casual")):
            self.assertEqual(system(question, kind).count("【口吻示范"), 1, question)
        for question, kind in (("今天天气不错。", "casual"),):
            self.assertNotIn("【口吻示范", system(question, kind))

    def test_stable_choice_and_size(self):
        note = ov.exemplar_note("为什么海水是咸的？", "casual")
        self.assertEqual(note, ov.exemplar_note("为什么海水是咸的？", "casual"))
        self.assertIn("不要照抄", note)
        self.assertLess(len(note), 420)

    def test_offline_mirror_equal(self):
        for question in ("为什么海水是咸的？", "推荐一副耳机", "怎么把旧毛衣收纳好？"):
            msgs = [{"role": "user", "content": question}]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(agent.compose_chat_system(msgs, question),
                                 plore.compose_system(msgs, question)[0], question)

    def test_standing_note_positive(self):
        note = agent.STANDING_VOICE_NOTE
        self.assertIn("先用一句她自己的判断", note)
        self.assertLessEqual(len(re.findall(r"[^。；]*不(?:用|谈|说|要)[^。；]*[。；]", note)), 2)
        self.assertEqual(note, plore.STANDING_VOICE_NOTE)


class FormatDefectTests(unittest.TestCase):
    def test_positive(self):
        for text, kind in (("1. 先洗\n2. 再晾\n3. 收好", "list"),
                           ("- 一\n- 二\n- 三", "list"),
                           ("一、准备\n二、出发\n三、回来", "list"),
                           ("## 原理\n水会蒸发。", "heading"),
                           ("**要点**\n多喝水。", "heading"),
                           ("这其实就是 machine learning 的做法。", "english"),
                           ("记得 keep it simple。", "english"),
                           ("Python 3.9 起也能这样写。", "english")):
            self.assertIn(kind, ov.format_defects(text), text)

    def test_negative(self):
        for text, question in (("先洗，再晾，最后收好。", ""),
                               ("```python\nfor i in range(3):\n    print(i)\n```\n这样就好。", ""),
                               ("用 `sorted` 就够了。", ""),
                               ("1. 先洗\n2. 再晾", ""),
                               ("第81号是我。", ""),
                               ("你说的 open source 我听过。", "open source 是什么"),
                               ("PV里的样子不必当真。", "")):
            self.assertEqual(ov.format_defects(text, question), [], text)

    def test_long_only_for_short_categories(self):
        long_text = "先说结论。" + "把东西分清楚再装箱，" * 20 + "就好。"
        self.assertIn("long", ov.format_defects(long_text, category="howto"))
        self.assertNotIn("long", ov.format_defects(long_text, category="comfort"))
        self.assertNotIn("long", ov.format_defects(long_text))
        self.assertNotIn("long", ov.format_defects("先说结论。很短。", category="science"))

    def test_code_request_routed_as_writing_still_checked(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
            return {"message": {"content": "先排好序再取中间。\n```python\nx = 1\n```\n试试看。"}}

        answer = "先排好序。\n```python\nx = 1\n```\n这要靠 Pillow 库。"
        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            agent.apply_persona_review(CFG, "帮我写个取中位数的函数", answer,
                                       turn_kind="writing_request")
        self.assertEqual(len(calls), 2)
        self.assertIn("英文词", calls[1]["messages"][-1]["content"])

    def test_review_prompt_names_family_detail(self):
        self.assertIn("没有交代的归属", agent.PERSONA_REVIEW_SYSTEM)

    def test_review_rewrites_list_answer(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
            return {"message": {"content": "先把土晾干再浇，盆底要能排水，放在亮处就好。"}}

        answer = "养花要点：\n1. 浇水\n2. 晒太阳\n3. 施肥"
        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(CFG, "花怎么养？", answer, turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("分点列表", calls[1]["messages"][-1]["content"])
        self.assertNotIn("1.", out)

    def test_clean_answer_not_rewritten(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}

        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            out = agent.apply_persona_review(
                CFG, "花怎么养？", "土干了再浇，放在亮处就好。", turn_kind="casual")
        self.assertEqual(len(calls), 1)
        self.assertEqual(out, "土干了再浇，放在亮处就好。")


class ForgotTests(unittest.TestCase):
    def test_forgot_with_known_facts_rewritten(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}
            return {"message": {"content": "外婆满头银发，爱听戏。"}}

        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            agent.apply_persona_review(CFG, "你外婆喜欢什么？", "这个我记不清了。",
                                       turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("不要说记不清", calls[1]["messages"][-1]["content"])

    def test_forgot_with_cards_asks_retry(self):
        def fake(cfg, payload, timeout=60):
            return {"message": {"content": json.dumps(CLEAN, ensure_ascii=False)}}

        cards = [{"id": "t:1", "title": "测试卡", "text": "黑塔邀我研究模拟宇宙。"}]
        signals = {}
        with patch.object(agent, "model_chat", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            agent.apply_persona_review(CFG, "黑塔邀你做什么？", "这件事我想不起来了。",
                                       turn_kind="lore", cards=cards, signals=signals)
        self.assertTrue(signals.get("unanswered"))

    def test_sanctioned_unknown_and_partial_answer_not_rewritten(self):
        self.assertTrue(agent._sanctioned_unknown("父亲的事，我记不清了。"))
        self.assertFalse(agent._sanctioned_unknown("外婆的事我记不清了。"))
        self.assertTrue(agent._uses_known_text("外婆满头银发，别的记不清了。",
                                               "外婆满头银发，爱听那戏。"))

    def test_plain_answer_no_note(self):
        self.assertFalse(ov.FORGOT_RE.search("外婆爱听戏，我记得很清楚。"))
        self.assertFalse(ov.FORGOT_RE.search("别忘了带伞。"))


class LeadInAndNameTests(unittest.TestCase):
    def test_bare_lead_in_shape(self):
        for text in ("你信吗？", "你听我说。", "我跟你讲个事。", "你猜怎么着？"):
            self.assertTrue(pr.bare_lead_in(text), text)
        for text in ("我是第81号。", "你外婆爱听戏。", "是母亲。", "两个人。",
                     "你要找的人是黑塔。", "她很安静。"):
            self.assertFalse(pr.bare_lead_in(text), text)

    def test_lead_in_dropped_with_source(self):
        for text in ("你信吗？官网说她是第81号。", "你听我说。PV里演过她弹琴。",
                     "我跟你讲个事。官网说她是第81号。"):
            out = pr.strip_record_talk(text)
            for lead in ("你信吗", "你听我说", "讲个事"):
                self.assertNotIn(lead, out, out)

    def test_fact_before_source_kept(self):
        out = pr.strip_record_talk("我是天才俱乐部第81号。你信吗？官网也这么写。")
        self.assertIn("第81号", out)

    def test_prune_bare_lead_in_only_is_empty(self):
        check = {"unknown_terms": [], "unknown_numbers": ["83"]}
        self.assertEqual(pr.prune_ungrounded("我跟你讲个事。黑塔是第83号。", check), "")

    def test_no_card_official_names_kept(self):
        answer = "你信吗？她叫流萤，也就是萨姆。"
        with contextlib.redirect_stdout(io.StringIO()):
            out, mode, _ = agent.guard_lore_answer(
                answer, [], question="那个穿装甲的女孩是谁？", turn_kind="lore")
        self.assertIn("流萤", out)
        self.assertIn("萨姆", out)
        self.assertEqual(mode, "pass")

    def test_no_card_invented_name_still_caught(self):
        check = pr.check_answer("她的妹妹叫星露草。", [], question="她有妹妹吗？",
                                     corpus=False)
        fixed = pr.trust_official_terms(dict(check, unknown_terms=["星露草"], ok=False))
        self.assertFalse(fixed["ok"])

    def test_identity_question_stays_strict(self):
        check = {"ok": False, "unknown_terms": ["黑塔", "匹诺康尼"], "unknown_numbers": [],
                 "style_issues": [], "missing_terms": [], "polarity_flip": False}
        self.assertFalse(pr.trust_official_terms(check, "你是谁？")["ok"])
        self.assertTrue(pr.trust_official_terms(check, "那位女士住在哪？")["ok"])

    def test_lead_in_kept_before_remaining_fact(self):
        out = pr.strip_record_talk("你听我说。官网说她是第81号。外婆爱听戏。")
        self.assertEqual(out, "你听我说。外婆爱听戏。")

    def test_trust_keeps_numbers(self):
        check = {"ok": False, "unknown_terms": ["流萤"], "unknown_numbers": ["99"],
                 "style_issues": [], "missing_terms": [], "polarity_flip": False}
        fixed = pr.trust_official_terms(check)
        self.assertEqual(fixed["unknown_terms"], [])
        self.assertFalse(fixed["ok"])

    def test_microscope_lens_kept(self):
        for text in ("显微镜的镜头只能说明细胞还活着。", "相机上的这枚镜头只能说明光线不够。"):
            self.assertEqual(pr.strip_record_talk(text), text)
        self.assertNotIn("镜头", pr.strip_record_talk("宣传镜头只能说明他出现过。"))

    def test_other_name_she_not_self(self):
        self.assertIsNone(pr.premise_check("黑塔她最喜欢的是人偶吧？"))
        self.assertFalse(pr._favorite_is_self("黑塔她"))
        self.assertTrue(pr._favorite_is_self("那她"))
        self.assertTrue(pr._favorite_is_self("阮梅她"))


if __name__ == "__main__":
    unittest.main()
