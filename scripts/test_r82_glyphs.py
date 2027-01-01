"""r82: name separator glyphs, noun audit and voice proper-noun report."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import persona_retrieval as pr  # noqa: E402
import persona_noun_audit as audit  # noqa: E402
import voice_metrics  # noqa: E402

MID = "·"
BULLET = "•"


class GlyphCanonicalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pr.load_cards()

    def test_bullet_name_restored_from_corpus(self):
        out = pr.complete_lore_names("可以用「终末视界%s飞跃开拓」提前进入。" % MID)
        self.assertIn("终末视界%s飞跃开拓" % BULLET, out)

    def test_katakana_dot_restored(self):
        out = pr.canonicalize_name_glyphs("终末视界・飞跃开拓")
        self.assertEqual(out, "终末视界%s飞跃开拓" % BULLET)

    def test_middle_dot_name_kept_and_fixed(self):
        self.assertEqual(pr.complete_lore_names("我是阮%s梅。" % MID), "我是阮%s梅。" % MID)
        self.assertEqual(pr.complete_lore_names("我是阮%s梅。" % BULLET), "我是阮%s梅。" % MID)

    def test_list_bullets_untouched(self):
        text = "清单：\n%s 第一点\n%s 第二点" % (BULLET, BULLET)
        self.assertEqual(pr.complete_lore_names(text), text)

    def test_card_glyph_preferred(self):
        cards = [{"text": "赞达尔%s壹是天才俱乐部第1号。" % BULLET}]
        out = pr.canonicalize_name_glyphs("赞达尔%s壹" % MID, cards)
        # 「·」 is attested in the corpus, but this turn's card writes 「•」.
        self.assertEqual(out, "赞达尔%s壹" % BULLET)

    def test_alias_glyph_follows_summary_without_cards(self):
        # r95 X1: 「·」 for this name exists only in the term list / keywords;
        # the card summary writes 「•」, which is the official spelling.
        self.assertEqual(pr.canonicalize_name_glyphs("赞达尔%s壹" % MID),
                         "赞达尔%s壹" % BULLET)

    def test_truncated_name_still_completed(self):
        out = pr.complete_lore_names("赞达尔%s壹%s桑是第1号。" % (BULLET, MID))
        self.assertIn("赞达尔%s壹%s桑原" % (BULLET, BULLET), out)

    def test_verbatim_card_copy_keeps_original_glyph(self):
        card = {"text": "也可以使用「终末视界%s飞跃开拓」提前进入。" % BULLET}
        self.assertEqual(pr.complete_dotted_names(card["text"], [card]), card["text"])


class NounAuditTests(unittest.TestCase):
    def kinds(self, text, question=""):
        return [issue["kind"] for issue in audit.audit_answer(text, question)]

    def test_glyph_flagged(self):
        self.assertIn("glyph", self.kinds("「终末视界%s飞跃开拓」" % MID))

    def test_missing_separator_flagged(self):
        self.assertIn("missing_sep", self.kinds("终末视界飞跃开拓也行。"))

    def test_near_miss_flagged(self):
        self.assertIn("near_miss", self.kinds("螺丝咕母是第76号。"))

    def test_quoted_unknown_flagged_unless_in_question(self):
        self.assertIn("quoted_unknown", self.kinds("「火星蕨」是我种的。"))
        self.assertNotIn("quoted_unknown",
                         self.kinds("「火星蕨」是你种的吧。", "你种的火星蕨长得好吗"))

    def test_clean_answer(self):
        self.assertEqual(self.kinds("我是阮%s梅，黑塔和螺丝咕姆都在空间站。" % MID), [])


class VoiceNounTests(unittest.TestCase):
    def test_homophone_passes_on_toneless_pinyin(self):
        # r87 V5: same toneless pinyin -> the audio said the name.
        report = voice_metrics.proper_noun_asr_report(
            "螺丝咕姆是天才俱乐部第76号。", "罗斯姑母是天才俱乐部第76号。")
        self.assertEqual(report["verdict"], "auto_pass_homophone")
        bad = [item for item in report["names"] if not item["ok"]]
        self.assertEqual(bad[0]["heard"], "罗斯姑母")
        self.assertTrue(bad[0]["homophone"])

    def test_pinyin_mismatch_needs_manual_review(self):
        report = voice_metrics.proper_noun_asr_report(
            "螺丝咕姆是天才俱乐部第76号。", "罗西古木是天才俱乐部第76号。")
        self.assertEqual(report["verdict"], "manual_review")
        self.assertFalse(report["names"][0]["homophone"])

    def test_tones_are_ignored(self):
        for ref, heard in (("流萤在等你。", "刘莹在等你。"),
                           ("厄兆来了。", "恶照来了。")):
            report = voice_metrics.proper_noun_asr_report(
                ref, heard, names=[ref[:2]])
            self.assertEqual(report["verdict"], "auto_pass_homophone", ref)

    def test_exact_transcript_passes(self):
        report = voice_metrics.proper_noun_asr_report(
            "螺丝咕姆是天才俱乐部第76号。", "螺丝咕姆是天才俱乐部第76号")
        self.assertEqual(report["verdict"], "auto_pass")


class AppWiringTests(unittest.TestCase):
    def test_final_emit_canonicalizes(self):
        source = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")
        # r99 Y1: the glyph step now lives in final_invariants(), which the
        # final emit calls on every path.
        self.assertIn("value = canonicalize_name_glyphs(value, cards)", source)
        self.assertIn("text = final_invariants(", source)
        import world_lore
        self.assertEqual(world_lore.canonicalize_name_glyphs(
            "终末视界%s飞跃开拓" % MID), "终末视界%s飞跃开拓" % BULLET)


if __name__ == "__main__":
    unittest.main()
