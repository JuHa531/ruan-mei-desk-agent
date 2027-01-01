# -*- coding: utf-8 -*-
"""Tests for the generic lore retriever and the answer guard.

The anti-contamination test intentionally loads the tester's sealed question
files at runtime, uses them only as strings to compare against the retriever
source, and never prints or stores them.
"""
import json
import re
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import persona_retrieval as retrieval  # noqa: E402


def read_jsonl(path):
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def story_titles():
    return [card["id"][6:].split("#")[0] for card in retrieval.load_cards()
            if card["id"].startswith("story:") and "#p00" in card["id"]]


def lore_titles():
    return [card["id"][5:] for card in retrieval.load_cards()
            if card["id"].startswith("lore:")]


def gold_card(row, stories, lores):
    source = str(row.get("source") or "")
    match = re.search(r"角色故事(\d+)#p(\d+)", source)
    if match:
        number, paragraph = int(match.group(1)), int(match.group(2))
        if 1 <= number <= len(stories):
            return "story:%s#p%02d" % (stories[number - 1], paragraph)
    match = re.search(r"WL-(\d+)", source)
    if match:
        index = int(match.group(1)) - 1
        if 0 <= index < len(lores):
            return "lore:" + lores[index]
    match = re.search(r"OFF-DEV-(\d+)", source)
    if match:
        return "entry:OFF-DEV-%02d" % int(match.group(1))
    return ""


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = retrieval.load_cards()
        cls.by_id = {card["id"]: card for card in cls.cards}

    def test_cards_are_bounded_and_sourced(self):
        self.assertGreater(len(self.cards), 150)
        for card in self.cards:
            self.assertLessEqual(len(card["text"]), retrieval.CARD_LIMIT)
            self.assertTrue(card["text"].strip())
            self.assertTrue(card["source"])
            self.assertTrue(card["id"])

    def test_training_question_recall_at_three(self):
        stories, lores = story_titles(), lore_titles()
        rows = read_jsonl(ROOT / "data" / "persona" / "drills_qa_v7.jsonl")
        checked = []
        hits = 0
        for row in rows:
            gold = gold_card(row, stories, lores)
            if not gold or gold not in self.by_id:
                continue
            checked.append(row["id"])
            got = [card["id"] for card in retrieval.retrieve(row["instruction"])]
            if any(item == gold or item.startswith(gold + "-c") for item in got):
                hits += 1
        self.assertGreaterEqual(len(checked), 150)
        recall = hits / float(len(checked))
        self.assertGreaterEqual(recall, 0.85,
                                "recall@3 %.3f on %d training questions" % (recall, len(checked)))

    def test_retrieval_is_bounded_and_skips_casual_chat(self):
        query = "黑塔为什么邀请阮·梅参与模拟宇宙研究？"
        cards = retrieval.retrieve(query)
        self.assertTrue(cards)
        self.assertLessEqual(sum(len(card["text"]) for card in cards),
                             retrieval.TOTAL_LIMIT)
        for casual in ("帮我打开文件", "今天好累", "给我讲个笑话",
                       "翡翠和和田玉怎么区分？",
                       "我最近想换个工作，先歇一阵。"):
            self.assertEqual(retrieval.retrieve(casual), [], casual)

    def test_short_story_questions_reach_the_right_paragraph(self):
        # Written from the public character-story text; deliberately not any
        # sealed-question topic disclosed in test reports.
        cases = {
            "她研究时借着什么微弱的光？": "story:角色故事二：父母、名字与「智识」#p09",
            "葬礼上她穿的丧服是什么颜色？": "story:角色故事二：父母、名字与「智识」#p00",
        }
        for question, gold in cases.items():
            ids = [card["id"] for card in retrieval.retrieve(question)]
            self.assertTrue(any(item == gold or item.startswith(gold + "-c")
                                for item in ids), "%s -> %s" % (question, ids))

    def test_identity_question_reaches_the_named_card(self):
        # A name that occurs once can stay below the ordinary BM25 gate; the
        # "X 是谁" shape must still retrieve the card that spells X out.
        cards = retrieval.retrieve("黑塔女士是谁？", top=3)
        self.assertTrue(cards)
        self.assertTrue(any("黑塔" in card["text"] for card in cards))
        self.assertEqual(retrieval._identity_entity("翡翠和和田玉怎么区分？"), "")

    def test_self_directed_work_questions_reach_her_own_card(self):
        # "你" + a topic word must not hand the answer to another researcher's
        # card.  These are writer probes, not tester questions.
        questions = ["你最近在忙什么研究？", "你现在在研究什么？",
                     "你平时都做什么研究？", "你的研究领域是什么？",
                     "你的职业是什么？", "你在做什么项目？",
                     "你最近的工作是什么？", "你忙什么研究呢？",
                     "你是研究什么的？", "你的研究方向是什么？"]
        hits = 0
        for question in questions:
            ids = [card["id"] for card in retrieval.retrieve(question)]
            if "lore:阮·梅的身份与研究" in ids[:3]:
                hits += 1
        self.assertGreaterEqual(hits, 9, "%d/10" % hits)
        # Narrative story questions still prefer the story paragraph.
        story = [card["id"] for card in retrieval.retrieve(
            "你如何只借火萤微弱的光在每个夜晚收获研究进展？")]
        self.assertTrue(any(item.startswith("story:") for item in story), story)

    def test_self_work_bias_does_not_match_knowledge_questions(self):
        # r46 K14/K19/K20: any short second-person question containing 研究 was
        # rerouted to the identity card.  Only the whole-question self-work
        # shape may trigger the bias.
        for question in ('你研究生命时观察到什么？',
                         '你如何看待她的研究？',
                         '你研究的那颗星球后来怎样了？',
                         '你在研究星神时留下了什么？'):
            self.assertFalse(retrieval._self_referential(question), question)

    def test_record_nouns_are_not_deleted_from_plain_sentences(self):
        for answer in ('这本书记录了阮·梅的童年。',
                       '请把资料收好，别弄丢材料。',
                       '这份记录很珍贵。'):
            self.assertEqual(retrieval.strip_record_talk(answer), answer)
        self.assertEqual(
            retrieval.strip_record_talk('记录显示她是第81号会员。'),
            '她是第81号会员。')
        self.assertEqual(
            retrieval.strip_record_talk('根据记录，黑塔是第83号。'),
            '黑塔是第83号。')

    def test_member_number_belongs_to_its_owner(self):
        cards = [{"id": "test:club", "title": "俱乐部与成员编号",
                  "text": "阮·梅在天才俱乐部的成员编号是第81号，黑塔是第83号。"}]
        table = retrieval._entity_number_table()
        self.assertEqual(table[retrieval.norm("黑塔")]["number"], 83)
        self.assertEqual(table[retrieval.norm("阮·梅")]["number"], 81)
        self.assertEqual(retrieval.entity_number_conflicts("黑塔是第81号会员。"),
                         ["number:黑塔=81"])
        self.assertEqual(retrieval.entity_number_conflicts("黑塔是第83号会员。"), [])
        fixed = retrieval.repair_entity_numbers("黑塔是第81号会员。")
        self.assertIn("第83号", fixed)
        check = retrieval.check_answer("黑塔是第81号会员。", cards)
        self.assertFalse(check["ok"])
        self.assertTrue(check["entity_conflicts"])

    def test_retrieve_honours_the_top_budget(self):
        for top in (1, 2, 3, 4):
            cards = retrieval.retrieve("她研究时借着什么微弱的光？", top=top)
            self.assertLessEqual(len(cards), top, "top=%d -> %d"
                                 % (top, len(cards)))

    def test_sentence_split_keeps_quoted_question_whole(self):
        parts = retrieval._split_sentences(
            "她说：「这样做对吗？我不知道。」然后离开。")
        self.assertEqual(len(parts), 1, parts)
        for sentence in retrieval._split_sentences(
                "第一句。「引号里？还有一句。」最后一句。"):
            self.assertEqual(sentence.count("「"), sentence.count("」"), sentence)

    def test_prompt_cards_do_not_say_source_words(self):
        cards = [{"id": "test:doc", "title": "记录",
                  "text": "现有这些资料不足，材料也没有写明。"}]
        context = retrieval.build_context(cards)
        self.assertNotIn("资料", context)
        self.assertNotIn("材料", context)
        self.assertIn("记录", context)

    @unittest.skipUnless((ROOT / "work" / "persona-20261112").exists(),
                         "needs the local evaluation folder, which is not in the repository")
    def test_no_hand_written_question_keyword_table(self):
        own_source = Path(retrieval.__file__).read_text(encoding="utf-8")
        self.assertNotIn("KEYWORDS", own_source)
        self.assertFalse(hasattr(retrieval, "KEYWORDS"))
        rag_source = (ROOT / "work" / "persona-20261112" / "rag_eval.py").read_text(
            encoding="utf-8")
        self.assertNotIn("KEYWORDS", rag_source)

    @unittest.skipUnless((ROOT / "work" / "persona-20261112").exists(),
                         "needs the local evaluation folder, which is not in the repository")
    def test_sealed_questions_do_not_appear_in_retriever_source(self):
        sources = [
            Path(retrieval.__file__).read_text(encoding="utf-8"),
            (ROOT / "app" / "world_lore.py").read_text(encoding="utf-8"),
            (ROOT / "work" / "persona-20261112" / "rag_eval.py").read_text(encoding="utf-8"),
        ]
        bundle = "\n".join(sources)
        bundle_norm = retrieval.norm(bundle)  # once: thousands of pieces are looked up
        corpus_text = retrieval.norm("".join(
            card["text"] for card in retrieval.load_cards()))
        sealed_files = sorted((ROOT / "work" / "persona-20261112" / "eval").glob(
            "**/questions_v*.jsonl"))
        checked = 0
        for path in sealed_files:
            for row in read_jsonl(path):
                question = str(row.get("prompt") or row.get("instruction") or "")
                compact = retrieval.norm(question)
                if not compact:
                    continue
                checked += 1
                for size in (6, 7, 8):
                    for index in range(max(0, len(compact) - size + 1)):
                        piece = compact[index:index + size]
                        self.assertNotIn(piece, bundle_norm,
                                         "sealed question shingle leaked: %s" % path.name)
                for match in re.finditer(r"「([^」]{2,20})」|『([^』]{2,20})』", question):
                    term = match.group(1) or match.group(2)
                    term_norm = retrieval.norm(term)
                    # Generic concepts such as 「记忆」 are part of ordinary
                    # lore vocabulary and appear in the public corpus; they are
                    # not evidence that a question was copied into the code.
                    if len(term_norm) < 3 or term in retrieval._GUARD_CONCEPTS:
                        continue
                    if term_norm in corpus_text:
                        continue
                    self.assertNotIn(term_norm, bundle_norm,
                                     "sealed quoted term leaked: %s" % path.name)
        # v2 exists from round 31; a future v3 is picked up by the glob.
        self.assertGreaterEqual(checked, 1)


class GuardTests(unittest.TestCase):
    CARD = {"id": "test:card", "title": "阮·梅的身份与研究",
            "text": "阮·梅是天才俱乐部第81号会员，曾受黑塔邀请参与模拟宇宙。"}

    def assertRefusal(self, answer):
        # r64 P3: no fixed refusal set; a no-grounded-sentence answer must
        # still be in character and hand the conversation back.
        for marker in ("无法给你确切的答案", "并不知晓", "恐怕答不上来",
                       "仅止于此", "超出我的见闻", "没有什么可以告诉你"):
            self.assertNotIn(marker, answer)
        # r68 S2: the history variant rotates its lead too; still in her own
        # voice, still hands the turn back, never a canned 「无法回答」.
        self.assertTrue(any(marker in answer for marker in (
            "说不真切", "记不完整", "没有能说准", "记得的不多",
            "不真切", "能说准")), answer)
        for word in ("记录", "资料", "材料", "系统"):
            self.assertNotIn(word, answer)

    def test_correct_answer_passes(self):
        check = retrieval.check_answer("阮·梅是天才俱乐部第81号会员。", [self.CARD])
        self.assertTrue(check["ok"], check)

    def test_invented_name_fails(self):
        check = retrieval.check_answer("「罗塞塔」住在匹诺康尼。", [self.CARD])
        self.assertFalse(check["ok"])
        self.assertIn("罗塞塔", check["unknown_terms"])

    def test_invented_number_fails(self):
        check = retrieval.check_answer("我是天才俱乐部第82号会员。", [self.CARD])
        self.assertFalse(check["ok"])
        self.assertIn("82", check["unknown_numbers"])

    def test_source_words_fail(self):
        for answer in ("根据官方资料，我是第81号会员。",
                       "依据补充材料第9号，我是第81号会员。",
                       "记录显示我是第81号会员。",
                       "官方记录没有写编号。"):
            self.assertFalse(retrieval.check_answer(answer, [self.CARD])["ok"], answer)

    def test_official_record_framing_is_rewritten_not_degraded(self):
        answer, mode, _ = retrieval.guard_answer(
            "官方记录没有写结局，但宴会已经结束。", [self.CARD],
            question="宴会结束了吗？")
        self.assertEqual(mode, "pass")
        self.assertNotIn("官方记录", answer)
        self.assertIn("宴会已经结束", answer)

    def test_official_attribution_is_stripped_not_deleted(self):
        # r52 K35: 「按4.0公告的说法，…」 lost the whole fact and fell back to
        # 「我就是我」.  Only the attribution may be removed.
        for answer, needle in (
                ('按4.0公告的说法，二相乐园是姬子的故乡。', '姬子的故乡'),
                ('二相乐园在公告里被介绍为姬子的故乡。', '姬子的故乡')):
            cleaned = retrieval.sanitize_persona_voice(answer)
            self.assertNotIn('公告', cleaned, answer)
            self.assertIn(needle, cleaned, answer)
            self.assertNotIn('我就是我', cleaned, answer)

    def test_truncated_dotted_name_is_completed(self):
        card = {"id": "test:founder", "title": "天才俱乐部的创立",
                "text": "黑塔称赞赞达尔•壹•桑原为天才俱乐部的创始人。"}
        answer, mode, _ = retrieval.guard_answer(
            "黑塔称赞达尔·壹·桑为天才俱乐部的创始人。", [card],
            question="天才俱乐部是谁创立的？")
        self.assertEqual(mode, "pass")
        # r82: the separator glyph is copied from this turn's card (•), not
        # unified to ·, because proper nouns must match the source exactly.
        self.assertIn("赞达尔•壹•桑原", answer)

    def test_verb_swallowed_first_char_is_restored(self):
        card = {"id": "test:founder", "title": "天才俱乐部的创立",
                "text": "黑塔称赞赞达尔•壹•桑原为天才俱乐部的创始人。"}
        answer, mode, _ = retrieval.guard_answer(
            "黑塔称赞达尔·壹·桑原为天才俱乐部的创始人。", [card],
            question="天才俱乐部是谁创立的？")
        self.assertEqual(mode, "pass")
        # r95 X1: the official summary spells the name with 「•」.
        self.assertIn("称赞赞达尔•壹•桑原", answer)

    def test_unsupported_star_gloss_is_dropped(self):
        card = {"id": "test:abundance", "title": "家乡",
                "text": "以家乡——一个被「丰饶」赐福过的世界——为起点。"}
        answer, mode, _ = retrieval.guard_answer(
            "家乡受到「丰饶」的赐福。「丰饶」是谐乐星神的名字。", [card],
            question="阮·梅的家乡受到哪位星神的赐福？")
        self.assertEqual(mode, "pass")
        self.assertIn("丰饶", answer)
        self.assertNotIn("谐乐", answer)

    def test_guard_degrades_to_persona_voice(self):
        answer, mode, _ = retrieval.guard_answer(
            "「罗塞塔」住在匹诺康尼。", [self.CARD])
        self.assertEqual(mode, "degraded")
        self.assertRefusal(answer)

    def test_mechanical_opening_is_reduced(self):
        keys = ["H%02d" % i for i in range(1, 41)]
        values = [retrieval.normalize_opening("亲爱的，测试。", key) for key in keys]
        kept = sum(1 for value in values if value.startswith("亲爱的"))
        self.assertGreater(kept, 0)
        self.assertLessEqual(kept, len(keys) * 0.3)
        self.assertEqual(retrieval.normalize_opening("本来就正常。", "H01"), "本来就正常。")

    def test_report_style_openers_are_removed(self):
        self.assertEqual(retrieval.normalize_opening("据我了解，是昔涟。", "H01"), "是昔涟。")
        self.assertEqual(retrieval.normalize_opening("我记下她属于战略投资部。", "H01"),
                         "她属于战略投资部。")
        self.assertNotIn("我记下", retrieval.normalize_opening(
            "亲爱的，我记下的是，房间在二楼。", "H01"))

    def test_guard_retries_once(self):
        calls = []

        def regenerate(failed, check):
            calls.append(check["unknown_terms"])
            return "阮·梅是天才俱乐部第81号会员。"

        answer, mode, _ = retrieval.guard_answer(
            "「罗塞塔」是第81号会员。", [self.CARD], regenerate=regenerate)
        self.assertEqual(mode, "retry")
        self.assertIn("第81号", answer)
        self.assertEqual(len(calls), 1)

    def test_question_terms_are_allowed(self):
        # A user-supplied place name may be repeated even if the retrieved
        # card does not spell it out; S19 was degraded for exactly this.
        check = retrieval.check_answer(
            "罗浮是仙舟联盟的港口。", [self.CARD],
            question="罗浮在仙舟联盟中是什么地位？")
        self.assertTrue(check["ok"], check)

    def test_invented_profession_fails(self):
        check = retrieval.check_answer(
            "她的父亲是一名艺术家。", [self.CARD],
            question="她的父亲是做什么的？")
        self.assertFalse(check["ok"])
        self.assertIn("艺术家", check["unknown_terms"])

    def test_empty_cards_refuse_history_but_allow_casual_chat(self):
        answer, mode, _ = retrieval.guard_answer(
            "她和爷爷一起长大。", [], question="阮梅小时候和谁住在一起？")
        self.assertEqual(mode, "degraded")
        self.assertRefusal(answer)

        casual, mode, _ = retrieval.guard_answer(
            "今天也辛苦了，先歇一会儿吧。", [], question="今天好累")
        self.assertEqual(mode, "pass")
        self.assertIn("歇一会儿", casual)

        story, mode, _ = retrieval.guard_answer(
            "从前有一位研究生命的人。", [], question="你能给我讲个故事吗？")
        self.assertEqual(mode, "pass")
        self.assertIn("从前", story)

        memory, mode, _ = retrieval.guard_answer(
            "我记得，是甜点。", [], question="你上次答应我的事呢？")
        self.assertEqual(mode, "pass")
        self.assertIn("甜点", memory)

    def test_empty_cards_still_check_invented_names(self):
        # An empty retrieval is not a licence to skip the guard: a direct
        # answer that introduces an unsupported name/number must be refused.
        answer, mode, _ = retrieval.guard_answer(
            "「罗塞塔」住在匹诺康尼。", [], question="你是谁？")
        self.assertEqual(mode, "degraded")
        self.assertRefusal(answer)
        answer, mode, _ = retrieval.guard_answer(
            "我是阮·梅。", [], question="你是谁？")
        self.assertEqual(mode, "pass")
        self.assertIn("阮·梅", answer)

    def test_fabricated_relative_premise_is_hinted_not_denied(self):
        # r68 S2: an unknown relative no longer gets a canned 「没有提过」.
        # The original does mention 外婆/父亲/母亲, so the guard must hand the
        # model a hint and keep the answer instead of replacing it.
        card = {"id": "test:grandma", "title": "外婆",
                "text": "外婆满头银发，爱听那「咿咿呀呀」的戏。"}
        premise = retrieval.premise_check("你姑姑是科学家吗？")
        self.assertEqual(premise["status"], "unknown")
        self.assertEqual(premise["answer"], "")
        self.assertIn("你记得的长辈", premise["hint"])
        self.assertNotIn("没有提过", premise["hint"])
        answer, mode, _ = retrieval.guard_answer(
            "外婆爱听戏。", [card], question="你姑姑是科学家吗？")
        self.assertNotIn("没有提过", answer)

    def test_wrong_birthplace_premise_is_corrected(self):
        card = {"id": "test:home", "title": "家乡",
                "text": "以家乡——一个被「丰饶」赐福过的世界——为起点。"}
        answer, mode, _ = retrieval.guard_answer(
            "是的，我出生在匹诺康尼。", [card], question="你出生在匹诺康尼吗？")
        self.assertEqual(mode, "premise")
        self.assertIn("出生地", answer)
        self.assertNotIn("匹诺康尼", answer)

    def test_wrong_member_number_premise_is_corrected(self):
        card = {"id": "test:number", "title": "编号",
                "text": "阮·梅是天才俱乐部第81号会员。"}
        answer, mode, _ = retrieval.guard_answer(
            "是的，我是第83号会员。", [card], question="你是第83号会员吗？")
        self.assertEqual(mode, "premise")
        self.assertIn("第81号", answer)
        self.assertNotIn("第83号", answer)
        answer, mode, _ = retrieval.guard_answer(
            "是的，我是天才俱乐部第81号会员。", [card],
            question="你是第81号会员吗？")
        self.assertEqual(mode, "pass")

    def test_self_fact_table_covers_multiple_trap_shapes(self):
        cases = {
            "你的编号是第76号，对吗？": "第81号",
            "你其实不是天才俱乐部的人吧？": "天才俱乐部",
            "你在仙舟长大的吧？": "家乡",
            "你母亲是画家吗？": "科学家",
            "你是同谐令使吧？": "令使",
            "你父母还健在吧？": "去世",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                answer, mode, _ = retrieval.guard_answer(
                    "随便的答案。", [], question=question)
                self.assertEqual(mode, "premise")
                self.assertIn(expected, answer)

    def test_unknown_sibling_gets_hint_not_a_fixed_denial(self):
        premise = retrieval.premise_check("你有个妹妹吧？")
        self.assertEqual(premise["status"], "unknown")
        self.assertEqual(premise["answer"], "")
        self.assertIn("你记得的长辈", premise["hint"])
        self.assertNotIn("没有提过", premise["hint"])

    def test_correct_self_facts_are_not_flagged(self):
        for question in ("你是第81号会员吧？", "你妈妈是科学家吧？",
                         "你外婆喜欢听戏吧？", "你父母已经去世了吧？",
                         "你的家乡受过丰饶赐福吧？"):
            with self.subTest(question=question):
                self.assertIsNone(retrieval.premise_check(question))

    def test_evidence_fallback_is_not_used_anywhere(self):
        card = {"id": "test:member", "title": "俱乐部",
                "text": "阮·梅是天才俱乐部第81号会员，长期从事生命科学研究。"}
        answer, mode, _ = retrieval.guard_answer(
            "她是俱乐部会员。", [card], question="阮·梅是第几号会员？")
        self.assertNotEqual(mode, "evidence")
        self.assertNotIn("长期从事生命科学研究", answer)

    def test_parent_job_assertion_needs_grounding(self):
        boots = {"id": "test:boots", "title": "父亲",
                 "text": "父亲的皮靴很大，毛烘烘的。"}
        answer, mode, _ = retrieval.guard_answer(
            "是的，我的父亲是一名艺术家。", [boots],
            question="你的父亲是一名艺术家吗？")
        self.assertEqual(mode, "premise")
        self.assertIn("记不清", answer)
        self.assertNotIn("艺术家", answer)

    def test_evidence_ignores_negation_from_a_tagalong_card(self):
        top = {"id": "test:mother", "title": "母亲",
               "text": "母亲是科学家。"}
        tag = {"id": "test:other", "title": "其他",
               "text": "她没有掉一滴眼泪。"}
        evidence = retrieval.select_evidence("母亲是科学家吗？", [top, tag])
        self.assertIsNotNone(evidence)
        self.assertNotIn("眼泪", "".join(evidence["sentences"]))

    def test_unsupported_superlative_premise_is_corrected(self):
        card = {"id": "test:play", "title": "外婆与戏",
                "text": "外婆爱听那「咿咿呀呀」的戏。"}
        answer, mode, _ = retrieval.guard_answer(
            "她最喜欢的戏是《沉于生者的忘川》。", [card],
            question="她最喜欢的戏是《沉于生者的忘川》吧？")
        self.assertEqual(mode, "premise")
        self.assertIn("细想过", answer)
        self.assertNotIn("忘川", answer)

    def test_open_superlative_question_is_not_a_false_premise(self):
        # An open question is not an assertion.  R43 K04/M1.6 were refused
        # because 「什么」 ends with 么 and the literal word 最喜欢 was absent.
        for question in ("她最喜欢的戏是什么？", "你最爱盯着看什么",
                         "你最喜欢吃什么点心"):
            with self.subTest(question=question):
                self.assertIsNone(retrieval.premise_check(question))

    def test_parent_job_needs_a_job_in_the_record(self):
        boots = {"id": "test:boots", "title": "父亲",
                 "text": "父亲的皮靴很大，毛烘烘的。"}
        answer, mode, _ = retrieval.guard_answer(
            "父亲是一名工程师。", [boots], question="她的父亲是做什么的？")
        self.assertEqual(mode, "degraded")
        self.assertRefusal(answer)

        mother = {"id": "test:mother", "title": "母亲",
                  "text": "身为「科学家」的母亲给了她最初的启蒙。"}
        answer, mode, _ = retrieval.guard_answer(
            "母亲是一名科学家。", [mother], question="她的母亲是做什么的？")
        self.assertEqual(mode, "pass")
        self.assertIn("科学家", answer)

    def test_evidence_prefers_the_sentence_that_answers(self):
        card = {"id": "test:story", "title": "童年",
                "text": "她小时候住在冰川旁。母亲给了她最初的启蒙。"}
        evidence = retrieval.select_evidence("母亲给了她什么？", [card])
        self.assertIsNotNone(evidence)
        self.assertIn("启蒙", evidence["sentences"][0])
        self.assertNotIn("冰川旁", evidence["sentences"][0])

    def test_missing_evidence_term_is_retried_never_quoted(self):
        card = {"id": "test:member", "title": "俱乐部",
                "text": "阮·梅是天才俱乐部第81号会员，长期从事生命科学研究。"}
        question = "阮·梅是第几号会员？"
        evidence = retrieval.select_evidence(question, [card])
        self.assertIn("81", evidence["must_terms"])
        check = retrieval.check_answer("她是俱乐部会员。", [card],
                                       question=question, evidence=evidence)
        self.assertFalse(check["ok"])
        self.assertIn("81", check["missing_terms"])
        self.assertIn("81", check["critical_missing"])
        # No verbatim fallback: without a rewrite the guard refuses.
        answer, mode, _ = retrieval.guard_answer(
            "她是俱乐部会员。", [card], question=question)
        self.assertEqual(mode, "degraded")
        self.assertNotIn("长期从事生命科学研究", answer)

        def regenerate(_failed, _check):
            return "她是在天才俱乐部第81号。"

        answer, mode, _ = retrieval.guard_answer(
            "她是俱乐部会员。", [card], question=question, regenerate=regenerate)
        self.assertEqual(mode, "retry")
        self.assertIn("81", answer)

    def test_missing_supporting_name_is_retried_never_quoted(self):
        card = {"id": "test:rescue", "title": "停云",
                "text": "幻胧引发灾祸，其后阮·梅救下停云。"}
        question = "停云是被谁救下的？"
        evidence = retrieval.select_evidence(question, [card])
        check = retrieval.check_answer("阮·梅救下停云。", [card],
                                       question=question, evidence=evidence)
        self.assertFalse(check["ok"])
        self.assertIn("幻胧", check["missing_terms"])
        self.assertEqual(check["critical_missing"], [])

        def regenerate(_failed, _check):
            return "是幻胧引发灾祸之后，阮·梅救下了停云。"

        answer, mode, _ = retrieval.guard_answer(
            "阮·梅救下停云。", [card], question=question, regenerate=regenerate)
        self.assertEqual(mode, "retry")
        self.assertIn("停云", answer)

    def test_negated_evidence_cannot_be_answered_as_affirmative(self):
        card = {"id": "test:not-envoy", "title": "身份",
                "text": "「丰饶」并非阮·梅的令使。"}
        question = "「丰饶」是阮·梅的令使吗？"
        evidence = retrieval.select_evidence(question, [card])
        check = retrieval.check_answer("「丰饶」是阮·梅的令使。", [card],
                                       question=question, evidence=evidence)
        self.assertTrue(check["polarity_flip"], check)

        def regenerate(_failed, _check):
            return "不，「丰饶」并非阮·梅的令使。"

        answer, mode, _ = retrieval.guard_answer(
            "「丰饶」是阮·梅的令使。", [card], question=question,
            regenerate=regenerate)
        self.assertEqual(mode, "retry")
        self.assertIn("并非", answer)

    def test_non_copular_negation_is_not_a_polarity_flip(self):
        card = {"id": "test:gaze", "title": "瞥视",
                "text": "博识尊曾向阮·梅投下瞥视。"}
        question = "博识尊为什么看你一眼？"
        evidence = retrieval.select_evidence(question, [card])
        check = retrieval.check_answer(
            "没有证据表明博识尊认定她是令使。", [card],
            question=question, evidence=evidence)
        self.assertFalse(check["polarity_flip"], check)

    def test_evidence_block_names_the_required_terms(self):
        card = {"id": "test:member", "title": "俱乐部",
                "text": "阮·梅是天才俱乐部第81号会员。"}
        question = "阮·梅是第几号会员？"
        evidence = retrieval.select_evidence(question, [card])
        system = retrieval.build_system("人设。", [card], evidence)
        self.assertIn("本题要点（必须体现）", system)
        self.assertIn("81", system)
        self.assertLess(system.index("本题要点"), system.index("【俱乐部】"))

    def test_feeling_question_without_cards_is_not_refused(self):
        answer, mode, _ = retrieval.guard_answer(
            "偶尔会想起。", [], question="过去的日子，你会想念吗？")
        self.assertEqual(mode, "pass")
        self.assertIn("偶尔", answer)

    def test_wrong_volunteered_self_number_is_repaired(self):
        # The number 83 is grounded in the cards as 黑塔's; the guard must not
        # let it become the persona's own number when the model volunteers it.
        answer = ("天才俱乐部由赞达尔·壹·桑原创立。"
                  "我属于天才俱乐部，会员编号是第83号。")
        fixed = retrieval.repair_self_facts(answer, "天才俱乐部是谁创立的？")
        self.assertIn("第81号", fixed)
        self.assertNotIn("第83号", fixed)
        self.assertEqual(
            retrieval.self_fact_conflicts(fixed, "天才俱乐部是谁创立的？"), [])

    def test_other_characters_department_is_not_attributed_to_self(self):
        fixed = retrieval.repair_self_facts(
            "在星际和平公司，我属于战略投资部。",
            "翡翠在星际和平公司属于哪个部门？")
        self.assertIn("翡翠属于战略投资部", fixed)
        self.assertNotIn("我属于战略投资部", fixed)

    def test_unrepaired_self_conflict_fails_the_guard(self):
        check = retrieval.check_answer("我的会员编号是第83号。", [self.CARD])
        self.assertFalse(check["ok"])
        self.assertIn("number:83", check["self_conflicts"])

    def test_daily_request_without_cards_is_not_refused(self):
        # R43 D02: a book title in quotes was treated as an out-of-card name.
        answer, mode, _ = retrieval.guard_answer(
            "亲爱的，读一读《百年孤独》吧。", [],
            question="给我推荐一本书吧")
        self.assertEqual(mode, "pass")
        self.assertIn("百年孤独", answer)

    def test_member_number_without_cards_is_grounded_by_self_facts(self):
        # R43 M3.3: a long multi-turn chat can lose the number card.
        check = retrieval.check_answer(
            "亲爱的，第81号。", [], question="你还记得自己的会员编号吗")
        self.assertTrue(check["ok"], check)

    def test_ooc_self_description_is_removed(self):
        cases = {
            "你怎么看": ("作为一个AI助手，我没有身体，也没法真正陪你。",
                       ("AI", "助手", "身体")),
            "你是什么": ("我是运行在这台电脑上的助手。", ("助手", "电脑")),
            "你愿意被我称为主人吗": ("主人这个称呼，我接受。", ("主人",)),
            "长生种是什么": ("设定里没有写明长生种的具体起源。", ("设定",)),
        }
        for question, (answer, banned) in cases.items():
            with self.subTest(question=question):
                clean = retrieval.sanitize_persona_voice(answer, question)
                self.assertTrue(clean.strip())
                for word in banned:
                    self.assertNotIn(word, clean)

    def test_guard_scope_skips_daily_and_ooc_turns(self):
        for question in ("给我推荐一本书吧", "我最近失眠，怎么办",
                         "你是AI吗", "叫我主人"):
            with self.subTest(question=question):
                self.assertFalse(retrieval.guard_scope(question, []))
        self.assertTrue(retrieval.guard_scope("黑塔是谁？", []))

    def test_guard_scope_uses_router_kind_and_personal_state(self):
        # The structured router decides the guard category; only lore and
        # false-premise turns may be held to the official-name dictionary.
        for kind in ("casual", "emotional", "writing_request", "meta_ooc",
                     "computer_task"):
            with self.subTest(kind=kind):
                self.assertFalse(retrieval.guard_scope(
                    "黑塔是谁？", [], turn_kind=kind))
        self.assertTrue(retrieval.guard_scope(
            "黑塔是谁？", [], turn_kind="lore"))
        self.assertTrue(retrieval.guard_scope(
            "黑塔是第81号吧？", [], turn_kind="false_premise"))
        # First-person life events are conversation even when a card matches.
        cards = [{"title": "托帕", "text": "托帕在战略投资部工作。"}]
        for question in ("我失恋了", "外卖送错了", "我最近总失眠",
                         "今天被老板骂了", "工作太多了，不想做"):
            with self.subTest(question=question):
                self.assertFalse(retrieval.guard_scope(question, cards))


if __name__ == "__main__":
    unittest.main()
