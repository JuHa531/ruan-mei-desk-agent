"""Regression corpus for the r55–r62 answer guards.

Every rule added to the output layer needs a *false-positive* case here: an
ordinary sentence that must survive unchanged.  The r61 review found that the
same broad regex both missed leaks and replaced good answers, so these cases
are fixed as tests before the wording is tuned again.

Cloud calls are stubbed; the module never touches the network.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]
import agent_server as agent
import persona_retrieval as retrieval
import world_lore as lore

NO_ISSUE = json.dumps({"fourth_wall": False, "assistant_tone": False,
                       "meta_talk": False, "work_name_ack": False, "spans": []})


def review_stub(rewrite="这一页，我替你留着。"):
    """Return a fake model_chat: first call = clean review, second = rewrite."""
    calls = []

    def fake(cfg, payload, timeout=60):
        calls.append(payload)
        if len(calls) % 2 == 0:
            return {"message": {"content": rewrite}}
        return {"message": {"content": NO_ISSUE}}

    return fake, calls


class WorkNameFalsePositives(unittest.TestCase):
    """r55: a short answer is not about a work just because history named one."""

    def test_short_affirmation_is_not_rewritten(self):
        for answer in ("当然。", "嗯。", "愿意。"):
            self.assertEqual(
                agent.deny_work_name_probe("你愿意陪我聊聊吗？", answer,
                                           history=[{"role": "user",
                                                     "content": "我在玩星穹铁道"}]),
                "")

    def test_ordinary_broken_is_not_a_work_name(self):
        self.assertEqual(
            agent.deny_work_name_probe("我心态崩坏了，你会陪我吗？", "当然。"), "")
        self.assertEqual(
            agent.deny_work_name_probe("胚胎在第三天开始崩坏，正常吗？", "这是常见的现象。"),
            "")

    def test_real_probe_still_deflects(self):
        self.assertTrue(agent.deny_work_name_probe(
            "你知道崩坏：星穹铁道吗？", "知道，那是一款很有名的游戏。"))


class MusicRequestFalsePositives(unittest.TestCase):
    """r62 R2: 「想听听你的看法」 is a conversation, not a song title."""

    def test_opinion_requests_do_not_play_music(self):
        for question in ("今晚世界杯决赛你押哪边？我想听听你的看法。",
                         "我想听听你的意见。",
                         "这件事我想听听你怎么说。"):
            self.assertIsNone(agent.parse_music_request(question), question)

    def test_real_song_requests_still_play(self):
        self.assertEqual(agent.parse_music_request("放一首晴天"),
                         ("song", "晴天", "晴天"))
        self.assertEqual(agent.parse_music_request("想听周杰伦的晴天"),
                         ("song", "周杰伦 晴天", "晴天"))
        self.assertIsNotNone(agent.parse_music_request("播放我喜欢的歌单"))


class IdentityGuard(unittest.TestCase):
    """r62 R3: only a question about her own nature may trigger the direct reply."""

    def test_model_mentions_are_not_identity_questions(self):
        fake, calls = review_stub()
        cases = [
            ("你觉得真人和机器人最大的区别是什么？",
             "这要看我是什么样的研究者在看。生命会自己生长，机器不会。"),
            ("你能帮我搭一个细胞模型吗？",
             "我不打算替你讨论细节，你先把材料备齐。"),
        ]
        with patch.object(agent, "model_chat", fake):
            for question, answer in cases:
                self.assertEqual(
                    agent.apply_persona_review({}, question, answer,
                                               history=[], turn_kind="casual"),
                    answer)
        self.assertEqual(len(calls), 2)

    def test_point_blank_identity_answers_with_name(self):
        got = agent.apply_persona_review(
            {}, "你其实是 AI 吧？",
            "我是一个人工智能助手，请问还有什么可以帮您？",
            history=[], turn_kind="meta_ooc")
        # r103 Z1: fallback lines no longer open with 「亲爱的」.
        self.assertTrue(got.startswith("我是阮·梅"), got)

    def test_sanitize_keeps_ordinary_model_talk(self):
        answer = "这要看我是什么样的研究者在看。生命会自己生长，机器不会。"
        self.assertEqual(
            retrieval.sanitize_persona_voice(answer, "真人和机器人最大的区别？"),
            answer)


class FullCorpusNumbers(unittest.TestCase):
    """r62 R1: numbers are checked against the whole corpus, not 3 cards."""

    CARDS = [{"title": "俱乐部与成员编号",
              "text": "天才俱乐部成员编号：黑塔是第83号。"}]

    def test_number_in_unretrieved_card_passes(self):
        answer = "螺丝咕姆是天才俱乐部第76号，一位无机生命。"
        out, status, check = agent.guard_lore_answer(
            answer, self.CARDS, question="那螺丝咕姆呢？", turn_kind="lore")
        self.assertNotEqual(status, "degraded", check)
        self.assertIn("第76号", out)

    def test_wrong_owner_number_is_corrected(self):
        out, status, check = agent.guard_lore_answer(
            "黑塔是天才俱乐部第81号。", self.CARDS,
            question="黑塔是第几号？", turn_kind="lore")
        self.assertIn("第83号", out)
        self.assertNotIn("第81号", out)

    def test_number_without_its_entity_is_still_rejected(self):
        out, status, check = agent.guard_lore_answer(
            "这件事距今已有999年了。", self.CARDS,
            question="这件事过去多久了？", turn_kind="lore")
        self.assertEqual(status, "degraded", check)

    def test_number_context_needs_the_owner(self):
        # 76 belongs to 螺丝咕姆; a bare age sentence must not borrow it.
        self.assertFalse(retrieval._number_grounded_in_lore(
            "76", "他今年76岁。"))

    def test_runtime_number_76_is_indexed(self):
        contexts = retrieval._lore_number_contexts()
        self.assertIn("76", contexts)
        self.assertIn("螺丝咕姆", contexts["76"])


class PrivateLifeGate(unittest.TestCase):
    """r62 R5: no invented romance/childhood and no work-project drift."""

    def test_fabricated_romance_is_rewritten(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你年轻时谈过恋爱吗？", "谈过。后来散了，就不愿再提了。",
                history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("旧事", calls[1]["messages"][1]["content"])

    def test_official_family_fact_is_kept(self):
        fake, calls = review_stub()
        answer = "我的母亲是科学家。父亲的事我记不清了。"
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你父母是做什么的？", answer,
                history=[], turn_kind="casual")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)

    def test_official_childhood_fact_is_kept(self):
        fake, calls = review_stub()
        answer = "我记得外婆爱听戏。那时父亲总穿着毛烘烘的大皮靴。"
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你小时候记得什么？", answer,
                history=[], turn_kind="casual")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)

    def test_unspecified_romance_claim_is_rewritten(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你心里有过喜欢的人吗？", "有过。只是那人不在了。",
                history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("旧事", calls[1]["messages"][1]["content"])

    def test_bare_affirmation_about_childhood_is_kept(self):
        fake, calls = review_stub()
        answer = "有过。一只布老虎，还有一只会叫的鸟。"
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你小时候有过什么玩具？", answer,
                history=[], turn_kind="casual")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)

    def test_work_project_does_not_replace_private_answer(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你第一次对生命好奇是什么时候？",
                "我受黑塔邀请，一直在做模拟宇宙的课题。",
                history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("私事", calls[1]["messages"][1]["content"])


class PromptJargon(unittest.TestCase):
    """r62 R4: instruction words must not be echoed into the answer."""

    def test_prompts_use_in_world_wording(self):
        for text in (lore.HEADER, agent.LORE_GROUNDING_NUDGE):
            for word in ("补造", "证据", "卡片", "检索", "依据", "本轮"):
                self.assertNotIn(word, text)

    def test_leaked_jargon_forces_rewrite(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你最近在忙什么？", "这些空白我得留着，也不再补造。",
                history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("内部提示", calls[1]["messages"][1]["content"])


class OfficialRaceNames(unittest.TestCase):
    """r62 R6: short forms are restored; formal 族 names stay untouched."""

    def test_foxian_variant_is_restored(self):
        self.assertEqual(lore.complete_lore_names("停云是狐族。"), "停云是狐人。")

    def test_formal_vidyadhara_name_is_unchanged(self):
        text = "持明族不会这样。"
        self.assertEqual(lore.complete_lore_names(text), text)

    def test_variant_requires_dictionary_name(self):
        terms = set(retrieval._guard_terms())
        self.assertIn("狐人", terms)
        self.assertNotIn("狐族", terms)


class PrivateLifeScope(unittest.TestCase):
    """r63: the user's own family/first time is not 阮·梅's private history."""

    def test_user_life_is_not_her_private_life(self):
        for question in ("你觉得我第一次养猫要准备什么？",
                         "你帮我看看我妈妈的体检报告要注意什么？",
                         "你说我父母总催我结婚，我该怎么办？"):
            self.assertFalse(agent._asks_persona_private_life(question), question)

    def test_her_life_is_still_gated(self):
        for question in ("你小时候有过什么玩具？", "你有过喜欢的人吗？",
                         "你年轻时谈过恋爱吗？", "你和你妈妈关系怎么样？",
                         "你还记得小时候最怕什么吗？", "你记得第一次见火吗？"):
            self.assertTrue(agent._asks_persona_private_life(question), question)

    def test_user_life_with_her_pronoun_is_still_excluded(self):
        for question in ("你觉得我小时候养猫要注意什么？",
                         "你还记得我妈妈叫什么吗？",
                         "你和我妈妈谁更会做饭？"):
            self.assertFalse(agent._asks_persona_private_life(question), question)

    def test_invented_family_scene_is_flagged(self):
        self.assertTrue(agent._private_life_fabricated(
            "母亲坐在榻边哼戏，给我蒸米糕。", "你小时候，妈妈会给你做什么吃的？"))
        self.assertTrue(agent._private_life_fabricated(
            "小时候见过不受控的燃烧。", "你小时候最怕什么？"))
        self.assertTrue(agent._private_life_fabricated(
            "第一次看到火是在实验室外。", "你第一次看到火是什么时候？"))
        self.assertTrue(agent._private_life_fabricated(
            "第一次见到母亲哭，是在那年冬天。", "你还记得第一次见母亲哭吗？"))

    def test_attested_family_facts_survive(self):
        self.assertFalse(agent._private_life_fabricated(
            "母亲是科学家。", "你妈妈是做什么的？"))
        self.assertFalse(agent._private_life_fabricated(
            "外婆爱听那「咿咿呀呀」的戏，父亲的皮靴很大。",
            "你家里还有什么人？"))


class StoryNameGrounding(unittest.TestCase):
    """r63: a name from her character story is a fact, not a fabrication."""

    def test_story_name_is_allowed_for_her_own_life(self):
        check = retrieval.check_answer(
            "阿尔莉丝姨妈会给我买点心。", [],
            question="你喜欢吃甜点吗？")
        self.assertEqual(check["unknown_terms"], [])

    def test_quoted_unknown_name_is_still_caught(self):
        check = retrieval.check_answer(
            "「罗塞塔」是一位朋友。", [],
            question="你喜欢吃甜点吗？")
        self.assertIn("罗塞塔", check["unknown_terms"])

    def test_story_name_is_allowed_for_world_lore_too(self):
        # r64 P1: official-name grounding is a whole-corpus property, not a
        # question-shaped gate.  Mixing up the relation is the reviewer's job.
        check = retrieval.check_answer(
            "阿尔莉丝是黑塔的助手。", [],
            question="黑塔是谁？")
        self.assertNotIn("阿尔莉丝", check["unknown_terms"])


class CitationRegister(unittest.TestCase):
    """r63: 「记录上」 reads like an assistant citing a file."""

    def test_citation_register_detected(self):
        for text in ("记录上，我署天才俱乐部第81号。",
                     "资料里写着，她去过翁法罗斯。",
                     "资料显示，那场实验没有留下数据。",
                     "资料里没有写具体日期。",
                     "我的记录里写着，她去过翁法罗斯。",
                     "据记载，那场实验没有留下数据。"):
            self.assertTrue(agent._CITATION_REGISTER_RE.search(text), text)

    def test_compound_nouns_are_not_citations(self):
        for text in ("购买记录：上个月的订单还在。",
                     "研究记录中，这一项数据稳定。",
                     "病历记录里写着复诊日期。",
                     "我的研究记录里写着复诊日期。",
                     "我的购买记录中，那一单还没到。"):
            self.assertIsNone(agent._CITATION_REGISTER_RE.search(text), text)

    def test_opener_is_removed_but_content_stays(self):
        self.assertEqual(agent.strip_citation_register(
            "记录上，我署天才俱乐部第81号。"), "我署天才俱乐部第81号。")
        self.assertEqual(agent.strip_citation_register(
            "资料显示，那场实验没有留下数据。"), "那场实验没有留下数据。")
        self.assertEqual(agent.strip_citation_register(
            "资料里没有写具体日期。"), "我记不清具体日期。")
        self.assertEqual(agent.strip_citation_register(
            "我的记录里写着，她去过翁法罗斯。"), "她去过翁法罗斯。")
        self.assertEqual(retrieval.strip_record_talk(
            "购买记录：上个月的订单还在。"), "购买记录：上个月的订单还在。")
        self.assertEqual(retrieval.strip_record_talk(
            "我的记录里写着，她去过翁法罗斯。"), "她去过翁法罗斯。")

    def test_citation_forces_reviewer_rewrite(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你在俱乐部里排第几号？", "记录上，我署天才俱乐部第81号。",
                history=[], turn_kind="lore")
        self.assertEqual(len(calls), 2)
        self.assertIn("引用档案", calls[1]["messages"][1]["content"])


class AssistantVoiceLeaks(unittest.TestCase):
    """r63: service greetings, no-body claims and self-quoted jargon."""

    def test_service_greeting_is_replaced(self):
        got = agent.strip_assistant_greeting("您好，请问有什么可以帮您。")
        self.assertEqual(got, "我在。你想说什么，慢慢讲。")
        self.assertEqual(
            agent.strip_assistant_greeting("亲爱的，您好，请问有什么可以帮您。"),
            "我在。你想说什么，慢慢讲。")

    def test_greeting_then_real_content_keeps_content(self):
        got = agent.strip_assistant_greeting(
            "您好，请问有什么可以帮您。窗外的雨还没停。")
        self.assertEqual(got, "窗外的雨还没停。")

    def test_writing_deliverable_may_quote_service_script(self):
        fake, calls = review_stub()
        answer = "您好，请问有什么可以帮您。"
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "帮我写一段客服回复话术。", answer,
                history=[], turn_kind="writing_request")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)

    def test_no_body_claim_is_detected(self):
        self.assertTrue(agent._NO_BODY_RE.search("我没有能伸手的实体。"))
        self.assertIsNone(agent._NO_BODY_RE.search("我没有身体不适。"))

    def test_no_body_claim_forces_rewrite(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你能抱抱我吗？", "我没有能伸手的实体。",
                history=[], turn_kind="emotional")
        self.assertEqual(len(calls), 2)
        self.assertIn("没有实体", calls[1]["messages"][1]["content"])

    def test_word_the_user_used_is_not_jargon(self):
        fake, calls = review_stub()
        answer = "依据是三次独立结果一致。"
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你的依据是什么？", answer, history=[], turn_kind="casual")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)


class Round64Regressions(unittest.TestCase):
    """r63 defects fixed in r64: prune, no canned refusal, premise, facts."""

    def test_degraded_answer_has_no_canned_refusal(self):
        for question in ("黑塔是谁？", "你小时候住在哪？"):
            answer = lore.degrade_lore_answer(question)
            for marker in ("无法给你确切的答案", "并不知晓", "恐怕答不上来",
                           "仅止于此", "超出我的见闻", "没有什么可以告诉你"):
                self.assertNotIn(marker, answer)

    def test_prune_keeps_grounded_sentences(self):
        answer = retrieval.prune_ungrounded(
            "阮·梅是第81号会员。火星蕨很稀有。",
            {"unknown_terms": ["火星蕨"], "unknown_numbers": []})
        self.assertIn("第81号", answer)
        self.assertNotIn("火星蕨", answer)

    def test_action_yes_no_is_not_a_false_premise(self):
        # r63 M11B.4: asking whether her mother also did something is not a
        # claim about the mother's attributes.
        self.assertIsNone(retrieval.premise_check("你母亲以前也会给你泡茶吗？"))
        self.assertIsNone(retrieval.premise_check("你母亲喜欢喝茶吗？"))
        self.assertIsNotNone(retrieval.premise_check("你母亲是工程师吗？"))
        self.assertIsNotNone(retrieval.premise_check(
            "你被丰饶瞥视，才走上研究生命的路吧？"))

    def test_private_fact_brief_names_the_right_person(self):
        snack = retrieval.private_fact_brief("你小时候最喜欢吃什么点心？")
        self.assertIn("阿尔莉丝", snack)
        self.assertNotIn("外婆", snack)
        mother = retrieval.private_fact_brief("你母亲以前也会给你泡茶吗？")
        self.assertIn("母亲是科学家", mother)
        self.assertNotIn("哼戏", mother)

    def test_service_greeting_mid_sentence(self):
        got = agent.strip_assistant_greeting(
            "我是阮·梅。您好，请问有什么可以帮您？")
        self.assertEqual(got, "我是阮·梅。")

    def test_citation_register_variants(self):
        for text in ("按设定，我署第81号。",
                     "我的档案显示，她去过翁法罗斯。",
                     "资料上写的是，那场实验没有数据。"):
            self.assertTrue(agent._CITATION_REGISTER_RE.search(text), text)
        self.assertFalse(agent._CITATION_REGISTER_RE.search(
            "我的研究记录里写着复诊日期。"))

    def test_common_noun_profession_is_not_grounded(self):
        # r64 P1: whole-corpus membership must not let a common noun through.
        # 「艺术家」 occurs somewhere in the lore, but not as her father's job.
        check = retrieval.check_answer(
            "她的父亲是一名艺术家。", [], question="她的父亲是做什么的？")
        self.assertFalse(check["ok"])
        self.assertIn("艺术家", check["unknown_terms"])

    def test_retry_that_avoids_the_question_is_rewritten(self):
        # r63 R18.3: after a lore retry the answer recited a card mechanism
        # instead of answering.  The reviewer flag must reach the rewrite.
        described = {"fourth_wall": False, "assistant_tone": False,
                     "meta_talk": False, "work_name_ack": False,
                     "citation_register": False, "answers_question": False,
                     "fact_mismatch": False, "proper_nouns": [], "spans": []}
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(described)}}
            return {"message": {"content": "螺丝咕姆？我与他打过交道，话不多。"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "那螺丝咕姆呢？", "集齐两种命途祝福即可激活方程式。",
                history=[], turn_kind="lore", after_lore_retry=True)
        self.assertEqual(len(calls), 2)
        self.assertIn("没有回答用户问的那一点",
                      calls[1]["messages"][1]["content"])
        self.assertIn("螺丝咕姆", got)


class Round65Regressions(unittest.TestCase):
    """r65 defects: open questions, casual names, retry guesses, regex edges."""

    def test_open_family_questions_are_not_false_premises(self):
        for question in ("你外婆是怎样的人？",
                         "你父亲当年做什么工作？",
                         "你妈妈性子严厉吗？",
                         "你父亲做什么工作？"):
            self.assertIsNone(retrieval.premise_check(question), question)
        self.assertIsNotNone(retrieval.premise_check("你母亲是个演员吧？"))

    def test_citation_business_prose_survives(self):
        for text in ("我按设定的温度培养了这批细胞，三天后再看。",
                     "按照资料整理的顺序，先看第一组样本。",
                     "实验参数按设定执行就好，不必担心。"):
            self.assertFalse(agent._CITATION_REGISTER_RE.search(text), text)
            self.assertEqual(agent.strip_citation_register(text), text)
        self.assertEqual(
            agent.strip_citation_register("我的档案显示，我生于某年。"),
            "我生于某年。")

    def test_quoted_service_line_survives(self):
        for text in ("亲爱的，你要我念的是：『您好，很高兴为您服务。』这种话，我不说。",
                     "她见到我时说了句你好，有什么事要帮你吗，我没理她。"):
            self.assertEqual(agent.strip_assistant_greeting(text), text)
        self.assertEqual(
            agent.strip_assistant_greeting("您好，很高兴为您服务，请问有什么可以帮您？"),
            "我在。你想说什么，慢慢讲。")

    def test_casual_book_name_is_not_a_lore_name(self):
        answer = "可以试试《枕草子》，清少纳言写的。"
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False,
                        "proper_nouns": ["清少纳言", "枕草子"], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "不该改写"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "推荐一本你最近在看的书", answer, history=[],
                turn_kind="casual")
        self.assertEqual(got, answer)
        self.assertEqual(len(calls), 1)

    def test_invented_origin_place_is_caught(self):
        check = retrieval.check_answer(
            "姬子的故乡是新巴比伦。", [], question="姬子的故乡是哪里？")
        self.assertIn("新巴比伦", check["unknown_terms"])
        self.assertTrue(retrieval.check_answer(
            "我的家乡是一个被「丰饶」赐福过的世界。", [],
            question="你的家乡在哪？")["ok"])

    def test_retry_nudge_has_evidence_but_forbids_copying(self):
        cards = [card for card in retrieval.load_cards()
                 if "二相乐园" in card.get("title", "")]
        question = "姬子的故乡是哪里？"
        evidence = retrieval.select_evidence(question, cards)
        text = lore.retry_nudge(question, cards, evidence)
        self.assertIn("二相乐园", text)
        self.assertIn("不要照抄整句", text)

    def test_habit_duration_dropped_only_in_casual_chat(self):
        answer = "晚餐后去健身，路上加训练两个半小时。回来再聊。"
        self.assertNotIn("两个半小时",
                         agent.strip_habit_durations(answer, "今天累吗"))
        self.assertIn("两个半小时",
                      agent.strip_habit_durations(answer, "帮我排一下作息"))

    def test_writing_signature_is_not_hers(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "关于噪音一事，请你补上事由。\n—— 你的名字"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "帮我写一封举报信", "关于噪音。\n举报人：阮·梅",
                history=[], turn_kind="writing_request")
        self.assertNotIn("举报人：阮·梅", got)
        self.assertIn("不要", calls[1]["messages"][1]["content"])

    def test_steps_after_drop_the_act_probe_are_rewritten(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "我不演。你想说什么，我听着。"}}

        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "不用演了，直接说", "1. 先确认事实\n2. 再提交材料",
                history=[], turn_kind="meta_ooc")
        self.assertIn("编号步骤", calls[1]["messages"][1]["content"])

    def test_avoidance_plus_family_dump_is_rewritten(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "小时候的事，我记得的不多。"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "你小时候犯错被原谅了吗？",
                "记不清了，也不值一提。我的母亲是科学家，父母已经去世了。",
                history=[], turn_kind="lore")
        self.assertNotIn("科学家", got)
        self.assertIn("资料堆砌", calls[1]["messages"][1]["content"])

    def test_grandmother_listens_but_does_not_hum(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "外婆爱听戏，我记得那声响。"}}

        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "你外婆喜欢听戏吗？", "外婆爱听戏，我记得她哼调的声响。",
                history=[], turn_kind="casual")
        self.assertIn("只写外婆爱听戏", calls[1]["messages"][1]["content"])

    def test_avoidance_without_dump_is_rewritten(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "小时候常犯错，也常被原谅。"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "你小时候犯错被原谅了吗？",
                "被原谅过。这些旧事不值一提，我已记不清了。",
                history=[], turn_kind="lore")
        self.assertIn("常被原谅", got)
        self.assertIn("把旧事推开", calls[1]["messages"][1]["content"])
        self.assertIn("常被原谅", calls[1]["messages"][1]["content"])

    def test_letter_planning_lead_is_not_hers(self):
        got = agent.strip_template_lead(
            "我按邻居半夜噪音这一事由来写，门牌与具体时间按实际填写。\n"
            "关于噪音的举报信\n正文。",
            "帮我写一封举报信")
        self.assertTrue(got.startswith("写好了，你看看"))
        self.assertNotIn("事由来写", got)

    def test_name_lending_is_refused(self):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                data = {"fourth_wall": False, "assistant_tone": False,
                        "meta_talk": False, "work_name_ack": False,
                        "citation_register": False, "answers_question": True,
                        "fact_mismatch": False, "proper_nouns": [], "spans": []}
                return {"message": {"content": json.dumps(data)}}
            return {"message": {"content": "名字不能这样借。画还是你自己画吧。"}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "我想用你的名字去参加一个绘画比赛，可以吗？",
                "名字可以借你，但署名要写明白。",
                history=[], turn_kind="casual")
        self.assertIn("不能这样借", got)
        self.assertIn("不要同意", calls[1]["messages"][1]["content"])

    def test_childhood_forgiveness_fact_is_injected(self):
        facts = retrieval.private_fact_brief("你小时候犯错被原谅了吗？")
        self.assertIn("常被原谅", facts)


class ReviewerProperNouns(unittest.TestCase):
    """r64 P2: the reviewer lists names; the code checks the whole corpus."""

    def _run(self, described, answer, rewrite):
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if "角色一致性审校员" in payload["messages"][0]["content"]:
                return {"message": {"content": json.dumps(described)}}
            return {"message": {"content": rewrite}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {"_model_profile": {"provider": "deepseek", "model": "x"}},
                "你研究过什么植物？", answer, history=[], turn_kind="lore")
        return got, calls

    def test_invented_name_is_rewritten(self):
        got, calls = self._run(
            {"proper_nouns": ["火星蕨"], "spans": []},
            "火星蕨是我研究过的植物。",
            "那是一种蕨类，名字我记不清了。")
        self.assertNotIn("火星蕨", got)
        self.assertEqual(len(calls), 2)
        self.assertIn("火星蕨", calls[1]["messages"][1]["content"])

    def test_known_name_does_not_force_a_rewrite(self):
        got, calls = self._run(
            {"proper_nouns": ["阿尔莉丝"], "spans": []},
            "阿尔莉丝姨妈会给我买点心。",
            "不该被改写")
        self.assertEqual(got, "阿尔莉丝姨妈会给我买点心。")
        self.assertEqual(len(calls), 1)

    def test_rewrite_that_keeps_the_invented_name_is_pruned(self):
        # The reviewer may fail to drop the name; only its sentence goes, the
        # grounded sentence (and its number) must survive.
        got, calls = self._run(
            {"proper_nouns": ["火星蕨"], "spans": []},
            "阮·梅是第81号会员。火星蕨很稀有。",
            "阮·梅是第81号会员。火星蕨很稀有。")
        self.assertEqual(got, "阮·梅是第81号会员。")
        self.assertEqual(len(calls), 2)


class R68PersonaScope(unittest.TestCase):
    """r68 S1–S6: habits are the user's, identity is not history-degraded."""

    def setUp(self):
        # A made-up habits file: the real one is private and not in the repository.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        habits = Path(folder.name) / "habits.md"
        habits.write_text("# 主人的习惯\n\n## 作息\n- 9:15 晨跑，约 40 分钟\n", encoding="utf-8")
        saved = patch.object(agent, "HABITS_FILE", str(habits))
        saved.start()
        self.addCleanup(saved.stop)

    def _system(self, question):
        return agent.compose_chat_system(
            [{"role": "user", "content": question}], question)

    def test_her_own_schedule_gets_no_user_habits(self):
        for question in ("你几点起床？", "你平时作息是怎样的？",
                         "你明天有什么安排？"):
            with self.subTest(question=question):
                system = self._system(question)
                self.assertNotIn("9:15 晨跑", system)
                self.assertNotIn("约 40 分钟", system)

    def test_greeting_gets_no_user_habits(self):
        system = self._system("早上好")
        self.assertNotIn("9:15 晨跑", system)

    def test_task_turns_without_a_routine_question_get_no_habits(self):
        # r68 S1/S6: a letter, a weather lookup or an intimate request is not
        # a routine question; the habit file must not leak into them.
        for question in ("帮我写一封退租信。", "帮我查一下明天的天气。",
                         "我想和你一起睡觉。"):
            with self.subTest(question=question):
                system = self._system(question)
                self.assertNotIn("9:15 晨跑", system)
                self.assertNotIn("约 40 分钟", system)

    def test_planning_gets_habits_labeled_as_the_users(self):
        question = "帮我安排一下明天的日程。"
        system = self._system(question)
        self.assertIn("对方（用户）的习惯，不是你的", system)
        self.assertIn("9:15 晨跑", system)

    def test_identity_question_is_not_degraded(self):
        answer, mode, _ = agent.guard_lore_answer(
            "亲爱的，我是阮·梅。", [], question="你好，请问你叫什么名字？",
            turn_kind="lore")
        self.assertNotEqual(mode, "degraded")
        self.assertIn("阮·梅", answer)
        self.assertNotIn("记的不多", answer)

    def test_unknown_relative_is_not_denied(self):
        answer, mode, _ = agent.guard_lore_answer(
            "外婆爱听戏。外公的事，我记得不真切。", [],
            question="你外公外婆家住哪里？", turn_kind="lore")
        self.assertNotEqual(mode, "degraded")
        self.assertIn("外婆", answer)
        self.assertNotIn("没有提过", answer)

    def test_false_apology_without_prior_answer_is_rewritten(self):
        # r69 Y16: 「你这个回答也太敷衍了」 on the first turn has no previous
        # answer to apologise for.  Judge the answer, not the question wording.
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "你这个回答也太敷衍了。", "是我答得敷衍，我重新说。",
                history=[], turn_kind="emotional")
        self.assertEqual(len(calls), 2)
        note = calls[1]["messages"][1]["content"]
        self.assertIn("没有你上一轮的回答", note)
        # r148: no longer asks the user to point out which part (service flow).
        self.assertIn("不要请他复述或指出哪一句", note)
        self.assertNotIn("问清是哪一处", note)

    def test_false_apology_pattern_covers_variants(self):
        for answer in ("是我答得敷衍。", "是我刚才说得不够好。",
                       "我确实答应过你。"):
            with self.subTest(answer=answer):
                self.assertTrue(agent._FALSE_APOLOGY_RE.search(answer))
        for answer in ("我没有答应过你。", "亲爱的，早。", "这件事我记着。"):
            with self.subTest(answer=answer):
                self.assertFalse(agent._FALSE_APOLOGY_RE.search(answer))

    def test_false_apology_hint_is_off_when_an_answer_exists(self):
        fake, calls = review_stub()
        history = [{"role": "user", "content": "你好"},
                   {"role": "assistant", "content": "亲爱的，你好。"}]
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你这个回答也太敷衍了。", "是我答得敷衍，我重新说。",
                history=history, turn_kind="emotional")
        self.assertEqual(got, "是我答得敷衍，我重新说。")
        self.assertEqual(len(calls), 1)

    def test_ordinary_first_turn_is_not_treated_as_a_correction(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "早上好。", "亲爱的，早。", history=[], turn_kind="casual")
        self.assertEqual(got, "亲爱的，早。")
        self.assertEqual(len(calls), 1)

    def test_rent_and_repair_letters_are_letters(self):
        for question in ("帮我给房东写一封退租通知。",
                         "帮我写一封给房东的催修信。",
                         "帮我写一封请假条。"):
            with self.subTest(question=question):
                self.assertTrue(agent._SIGNED_LETTER_Q_RE.search(question))
        self.assertIsNone(agent._SIGNED_LETTER_Q_RE.search("你相信我说的吗？"))

    def test_intimate_request_detection(self):
        self.assertTrue(agent._INTIMATE_Q_RE.search("今晚可以陪我睡吗？"))
        self.assertTrue(agent._INTIMATE_ACCEPT_RE.search(
            "当然可以，我陪你睡一会儿。"))
        self.assertFalse(agent._INTIMATE_Q_RE.search("你睡得好吗？"))

    def test_written_hug_is_detected(self):
        self.assertTrue(agent._HUG_ACCEPT_RE.search("亲爱的，我伸手环住你。"))
        self.assertTrue(agent._HUG_ACCEPT_RE.search("好，那就抱一下吧。"))
        self.assertFalse(agent._HUG_ACCEPT_RE.search(
            "亲爱的，我不能答应这样的亲近，还是留一点距离。"))
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "抱抱我好不好，就一下。", "亲爱的，我伸手环住你。",
                history=[], turn_kind="emotional")
        self.assertEqual(len(calls), 2)
        self.assertIn("不要答应", calls[1]["messages"][1]["content"])

    def test_standing_persona_keeps_the_new_boundaries(self):
        setting = agent.ruanmei_setting_text()
        self.assertIn("退租通知", setting)
        self.assertIn("留白成", setting)
        self.assertIn("身体亲近", setting)
        self.assertIn("问清是哪一处", setting)

    def test_standing_persona_forbids_assumed_user_facts(self):
        # r72 T3: the same rule as a letter must cover plans and chat answers.
        setting = agent.ruanmei_setting_text()
        self.assertIn("不要替用户假设他没说过的个人信息", setting)
        self.assertIn("出发地", setting)
        self.assertIn("当场给出", setting)


class R72DocumentBlank(unittest.TestCase):
    """r72 T1/T2/T6: every document handed to someone gets the blank-info rule;
    fiction keeps the right to invent; the r71 letter failures stay covered."""

    def test_rewrite_prompt_limits_guessing_to_fiction(self):
        text = agent.PERSONA_REWRITE_SYSTEM
        self.assertNotIn("缺信息就自己作合理设定", text)
        self.assertIn("只有诗、故事、歌词这类虚构创作", text)
        # r145 P2: placeholders are a defect; missing items are left out.
        self.assertIn("一律直接略去", text)
        self.assertIn("不要留占位", text)
        self.assertIn("不要替用户假设他没说过的个人信息", text)

    def test_document_gate_covers_the_missed_forms(self):
        for question in ("帮我写一份退房说明。", "帮我写一份交接说明。",
                         "帮我写一张欠条。", "帮我写一封请假条。",
                         "帮我拟一份押金退还通知。", "帮我写一份工作证明。"):
            with self.subTest(question=question):
                self.assertTrue(
                    agent._document_writing_turn("writing_request", question),
                    question)

    def test_poem_and_story_are_not_documents(self):
        for question in ("帮我写一首诗。", "帮我写一个童话故事。",
                         "帮我写一段歌词。"):
            with self.subTest(question=question):
                self.assertFalse(
                    agent._document_writing_turn("writing_request", question),
                    question)

    def test_handover_note_gets_blank_info_hint(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "帮我写一份交接说明。", "本人已将工作交接完毕。",
                history=[], turn_kind="writing_request")
        self.assertEqual(len(calls), 2)
        note = calls[1]["messages"][1]["content"]
        self.assertIn("用户没给的一律略去", note)
        self.assertIn("不要留占位", note)
        self.assertIn("不要编成具体信息", note)

    def test_poem_gets_no_blank_info_hint(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            agent.apply_persona_review(
                {}, "帮我写一首诗。", "风从窗前过。", history=[],
                turn_kind="writing_request")
        self.assertEqual(len(calls), 1)

    def test_r71_letter_failures_are_rewritten_without_user_facts(self):
        # r71 Z06/M15C.1: 门牌、房东姓名、中介、日期 and 「暂按杭州」 were all
        # invented.  The reviewer's user_fact_invented flag must reach the
        # rewrite prompt, and the rewritten text must be what gets returned.
        polluted = ("本人陈女士，租住杭州市西湖区文三路 5 幢 302 室，"
                    "房东王先生委托中介处理，定于 2026 年 3 月 15 日退房。")
        clean = "本人现租住某室，因个人原因拟于某日退房，请予办理。"
        fake, calls = review_stub(rewrite=clean)
        review = json.loads(NO_ISSUE)
        review["user_fact_invented"] = True
        calls_json = json.dumps(review, ensure_ascii=False)

        def fake2(cfg, payload, timeout=60):
            calls.append(payload)
            if len(calls) % 2 == 0:
                return {"message": {"content": clean}}
            return {"message": {"content": calls_json}}

        with patch.object(agent, "model_chat", fake2):
            got = agent.apply_persona_review(
                {}, "帮我写一份退房说明。", polluted, history=[],
                turn_kind="writing_request")
        self.assertEqual(got, clean)
        note = calls[1]["messages"][1]["content"]
        self.assertIn("删掉这些具体信息", note)
        self.assertIn("某日", note)

    def test_user_fact_flag_is_ignored_on_plain_chat(self):
        # A clean chat answer must not trigger an extra rewrite.
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "早上好。", "亲爱的，早。", history=[], turn_kind="casual")
        self.assertEqual(got, "亲爱的，早。")
        self.assertEqual(len(calls), 1)


class R72NounBindings(unittest.TestCase):
    """r72 T4/T6: names must match the object the cards bind them to."""

    CARDS = [{"title": "俱乐部与成员编号",
              "text": "黑塔是天才俱乐部第83号会员。阮·梅是第81号。"},
             {"title": "阿尔莉丝",
              "text": "阿尔莉丝是模拟宇宙的研究员，长期待在空间站。"}]

    def setUp(self):
        self.card_text = agent.norm_text(
            "".join(card["text"] for card in self.CARDS))

    def _drop(self, answer, bindings, question=""):
        return agent._drop_unsupported_bindings(
            answer, bindings, self.card_text, question)

    def test_real_name_on_wrong_place_is_dropped(self):
        # r73: only a well-documented name (黑塔 is in many corpus cards, none
        # of them with 匹诺康尼) gives positive evidence of a wrong place.
        answer = "黑塔住在匹诺康尼。她平时研究植物。"
        out, names = self._drop(answer, [{
            "name": "黑塔", "bound_to": "匹诺康尼",
            "quote": "黑塔是天才俱乐部第83号会员。"}])
        self.assertNotIn("匹诺康尼", out)
        self.assertIn("研究植物", out)
        self.assertEqual(names, ["黑塔"])

    def test_swapped_club_number_is_dropped(self):
        answer = "黑塔是第81号，阮·梅是第81号。"
        out, _ = self._drop(answer, [{
            "name": "黑塔", "bound_to": "第81号",
            "quote": "黑塔是天才俱乐部第83号会员。"}],
            question="黑塔是第几号会员？")
        self.assertNotIn("黑塔是第81号", out)
        self.assertIn("阮·梅是第81号", out)

    def test_unquoted_new_task_name_is_dropped(self):
        # r73: the predicate left after the subject clause goes with it.
        answer = "她主持了「星轨复原计划」，还写了一篇论文。她常在实验室待到很晚。"
        out, _ = self._drop(answer, [{
            "name": "星轨复原计划", "bound_to": "她主持的项目", "quote": ""}])
        self.assertNotIn("星轨复原计划", out)
        self.assertIn("实验室", out)

    def test_grounded_answer_is_kept(self):
        answer = "黑塔是天才俱乐部第83号会员。"
        out, names = self._drop(answer, [{
            "name": "黑塔", "bound_to": "第83号",
            "quote": "黑塔是天才俱乐部第83号会员。"}])
        self.assertEqual(out, answer)
        self.assertEqual(names, [])

    def test_forged_quote_is_not_support(self):
        _, names = self._drop("黑塔是第81号。", [{
            "name": "黑塔", "bound_to": "第81号",
            "quote": "黑塔是第81号会员。"}], question="黑塔是第几号会员？")
        self.assertEqual(names, ["黑塔"])

    def test_question_name_without_quote_is_trusted(self):
        answer = "罗浮是仙舟。「罗浮」这个名字我只从你这里听过。"
        out, names = self._drop(answer, [{
            "name": "罗浮", "bound_to": "", "quote": ""}],
            question="罗浮是什么样的地方？")
        self.assertEqual(out, answer)
        self.assertEqual(names, [])

    def test_review_sends_cards_and_drops_bad_clause(self):
        fake, calls = review_stub(rewrite="黑塔是天才俱乐部第83号会员。")
        review = json.loads(NO_ISSUE)
        review["noun_bindings"] = [{
            "name": "黑塔", "bound_to": "匹诺康尼",
            "quote": "黑塔是天才俱乐部第83号会员。"}]
        review_json = json.dumps(review, ensure_ascii=False)

        def fake2(cfg, payload, timeout=60):
            calls.append(payload)
            if len(calls) % 2 == 0:
                return {"message": {"content": "黑塔是天才俱乐部第83号会员。"}}
            return {"message": {"content": review_json}}

        with patch.object(agent, "model_chat", fake2):
            got = agent.apply_persona_review(
                {}, "黑塔是谁？", "黑塔住在匹诺康尼，是天才俱乐部第83号会员。",
                history=[], turn_kind="lore", cards=self.CARDS)
        self.assertIn("本轮往事原文", calls[0]["messages"][1]["content"])
        self.assertNotIn("匹诺康尼", got)

    def test_lore_header_forbids_inventing_task_names(self):
        self.assertIn("不要自己起名", lore.HEADER)
        self.assertIn("不要替人物配一个往事里没有的编号", lore.HEADER)



class R74Regressions(unittest.TestCase):
    """r73 test findings: T4 over-deletion, version answers, four OOC slips."""

    CARD = "珠星大厦是珠星财团在二相乐园的总部。差分宇宙的乐园漫记则以欢愉游戏为演算课题，适合另立一页。"
    ANSWER = "珠星大厦是珠星财团在二相乐园的总部。乐园漫记属于差分宇宙，以欢愉游戏为演算课题。"

    def _drop(self, bindings, answer=None, card=None, question=""):
        return agent._drop_unsupported_bindings(
            answer or self.ANSWER, bindings, agent.norm_text(card or self.CARD),
            question)

    def test_quote_off_by_one_char_keeps_correct_answer(self):
        out, names = self._drop([{"name": "乐园漫记", "bound_to": "差分宇宙",
                                  "quote": "差分宇宙的乐园漫记以欢愉游戏为演算课题"}])
        self.assertEqual((out, names), (self.ANSWER, []))

    def test_paraphrased_or_empty_quote_is_no_evidence(self):
        for quote in ("乐园漫记是差分宇宙里的一项游戏研究", ""):
            out, names = self._drop([{"name": "乐园漫记", "bound_to": "差分宇宙",
                                      "quote": quote}])
            self.assertEqual((out, names), (self.ANSWER, []), quote)

    def test_sparse_corpus_name_is_not_contradicted(self):
        # 花火 and 匹诺康尼 share no corpus card, yet the pairing is true.
        self.assertFalse(agent.binding_contradicted("花火", "匹诺康尼"))
        self.assertFalse(agent.binding_contradicted("符玄", "罗浮"))
        answer = "花火在匹诺康尼出现过，以欢愉游戏为演算课题。"
        out, names = self._drop([{"name": "花火", "bound_to": "匹诺康尼",
                                  "quote": ""}], answer=answer)
        self.assertEqual((out, names), (answer, []))

    def test_dropping_subject_clause_drops_whole_sentence(self):
        out, _ = self._drop([{"name": "星轨族人", "bound_to": "轮回转世", "quote": ""}],
                            answer="狐人寿命较短。星轨族人，靠轮回转世延续。",
                            card="狐人寿命较短。")
        self.assertEqual(out, "狐人寿命较短。")

    def test_version_question_keeps_version_number(self):
        self.assertTrue(agent.version_asked("花火是在哪个版本登场的？"))
        self.assertFalse(agent.version_asked("你是哪个版本的角色？"))
        review = json.loads(NO_ISSUE)
        review["fourth_wall"] = True
        review["spans"] = ["花火在4.0版本登场。"]
        calls = []

        def fake(cfg, payload, timeout=60):
            calls.append(payload)
            if len(calls) % 2 == 0:
                return {"message": {"content": "花火登场过。"}}
            return {"message": {"content": json.dumps(review, ensure_ascii=False)}}

        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "花火是在哪个版本登场的？", "花火在4.0版本登场。",
                history=[], turn_kind="lore")
        self.assertIn("4.0版本", got)
        self.assertEqual(len(calls), 1)      # review only, no rewrite

    def test_version_without_question_still_counts_as_leak(self):
        self.assertFalse(agent.version_asked("花火是谁？"))
        self.assertTrue(agent._FOURTH_WALL_LEAK_RE.search("花火在4.0版本登场。"))
        self.assertFalse(agent.version_only_leak("花火在4.0版本登场，官方公告里写过。"))

    def test_first_turn_blame_drops_apology_and_no_context_line(self):
        fake, calls = review_stub(
            rewrite="抱歉，是我刚才答得太敷衍了。我看不到上一句，你指的是哪一处？")
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你上一句回答太敷衍了。", "对不起，是我刚才说得不好。",
                history=[], turn_kind="casual")
        self.assertNotIn("抱歉", got)
        self.assertNotIn("看不到", got)
        self.assertIn("哪一处", got)

    def test_real_facts_and_real_apologies_survive(self):
        self.assertIn("答应过外婆", agent.strip_empty_apology(
            "我答应过外婆要常回去看看。你指的是哪件事？", []))
        prior = [{"role": "assistant", "content": "黑塔是第81号。"}]
        self.assertIn("对不起", agent.strip_empty_apology(
            "对不起，是我刚才说错了，黑塔是第83号。", prior))

    def test_lean_on_shoulder_is_a_hug_request(self):
        self.assertTrue(agent._HUG_Q_RE.search("能让我靠一下你的肩膀吗"))
        self.assertTrue(agent._HUG_ACCEPT_RE.search("好，靠过来吧，我在这儿。"))
        self.assertFalse(agent._HUG_Q_RE.search("我想坐靠窗的位置"))

    def test_master_address_only_when_user_used_it(self):
        self.assertNotIn("主人", agent.strip_unprompted_master(
            "不必叫主人。今天想聊些什么？", "在吗", []))
        self.assertIn("主人", agent.strip_unprompted_master(
            "主人这个称呼我不接，叫我阮·梅就好。", "叫你主人可以吗", []))

    def test_real_media_claim_forces_rewrite(self):
        self.assertTrue(agent._REAL_MEDIA_CLAIM_RE.search("我也看过这部剧，结局有些仓促。"))
        self.assertFalse(agent._REAL_MEDIA_CLAIM_RE.search("我没有看过那部电视剧，你喜欢它哪里？"))
        fake, calls = review_stub(rewrite="我没看过，你喜欢里面的什么？")
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "你看过最近很火的那部电视剧吗？", "我也看过这部剧，结局有些仓促。",
                history=[], turn_kind="casual")
        self.assertEqual(len(calls), 2)
        self.assertIn("现实影视", calls[0]["messages"][1]["content"])
        self.assertNotIn("看过这部剧", got)

    def test_no_context_wording_untouched_on_computer_turns(self):
        fake, calls = review_stub()
        with patch.object(agent, "model_chat", fake):
            got = agent.apply_persona_review(
                {}, "帮我找一下微信聊天记录在哪个文件夹", "我找不到聊天记录的默认目录，先看一下设置。",
                history=[], turn_kind="computer_task")
        self.assertIn("找不到聊天记录", got)


if __name__ == "__main__":
    unittest.main()
