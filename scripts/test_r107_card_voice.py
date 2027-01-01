# -*- coding: utf-8 -*-
"""r107: retrieval cards must not carry game-wiki wording into answers.

Cards are rewritten through data/persona/card_voice_overrides_v1.json; these
checks keep the rewrite honest: no audit hit remains, every override targets a
real card, and proper nouns / quoted names / exact terms survive verbatim.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_retrieval as retrieval  # noqa: E402
import persona_voice_audit as audit  # noqa: E402

_QUOTE = re.compile(r"「([^」]+)」")


def _raw_cards():
    original, dedup = audit.load_overrides, retrieval._drop_corpus_duplicates
    audit.load_overrides = lambda *args: {}
    retrieval._drop_corpus_duplicates = lambda cards: cards
    try:
        return {c["id"]: c for c in retrieval.load_cards(refresh=True)}
    finally:
        audit.load_overrides, retrieval._drop_corpus_duplicates = original, dedup
        retrieval.load_cards(refresh=True)


class CardVoiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = _raw_cards()
        dedup = retrieval._drop_corpus_duplicates
        retrieval._drop_corpus_duplicates = lambda cards: cards
        try:
            cls.cards = {c["id"]: c for c in retrieval.load_cards(refresh=True)}
        finally:
            retrieval._drop_corpus_duplicates = dedup
            retrieval.load_cards(refresh=True)
        cls.overrides = audit.load_overrides()

    def test_no_card_hits_audit_after_overrides(self):
        hits = audit.audit_cards(retrieval.load_cards(refresh=True))
        hits += audit.audit_cards(list(self.cards.values()))
        self.assertEqual(hits, [], hits[:3])

    def test_overrides_target_existing_cards(self):
        self.assertGreaterEqual(len(self.overrides), 30)
        for card_id in self.overrides:
            self.assertTrue(card_id in self.raw, card_id)

    def test_dropped_cards_leave_retrieval(self):
        for card_id, entry in self.overrides.items():
            if entry.get("drop"):
                self.assertFalse(card_id in self.cards, card_id)

    def test_proper_nouns_survive_verbatim(self):
        exact = retrieval._exact_terms()
        for card_id, entry in self.overrides.items():
            if entry.get("drop"):
                continue
            old = self.raw[card_id]["title"] + "：" + self.raw[card_id]["text"]
            new = self.cards[card_id]["title"] + "：" + self.cards[card_id]["text"]
            for term in entry.get("keep_terms") or []:
                self.assertIn(term, old, (card_id, term))
                self.assertIn(term, new, (card_id, term))
            for term in set(_QUOTE.findall(old)):
                self.assertIn("「%s」" % term, new, (card_id, term))
            for term in exact:
                if term in old and len(term) >= 2:
                    self.assertIn(term, new, (card_id, term))
            # separator glyphs are part of the name: never swap or drop them
            for glyph in ("•", "·"):
                self.assertEqual(glyph in old, glyph in new, (card_id, glyph))

    def test_release_kept_out_of_sentences(self):
        for card_id, entry in self.overrides.items():
            if entry.get("release"):
                text = self.cards[card_id]["text"]
                self.assertTrue(text.endswith("〔%s〕" % entry["release"]), card_id)
                self.assertNotIn("版本", text)

    def test_in_world_wording_not_flagged(self):
        for sentence in ("我把这次的实验记录整理好了。", "年表记载星核落到地表。",
                         "千星纪游记下了四末说。", "阿哈开启最后的幻月游戏。",
                         "我记下了你的话。", "我把这件事记在心里。"):
            self.assertEqual(audit.find(sentence), [], sentence)

    def test_meta_wording_flagged(self):
        for sentence in ("这是我作为可操作角色的战斗定位。", "配队表把我归在同谐。",
                         "当前记录不足以判断。", "4.1版本开放了新任务。",
                         "合作档案的编号字段", "HoYoWiki成员表"):
            self.assertTrue(audit.find(sentence), sentence)


if __name__ == "__main__":
    unittest.main()
